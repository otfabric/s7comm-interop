// The client role: Snap7's own client (Cli_* of snap7.h) behind the container
// contract. It reports what it saw as one JSON document and judges nothing;
// interop-probe compares that with a fixture's expectations.
#include "client.hpp"

#include <arpa/inet.h>
#include <netdb.h>
#include <sys/socket.h>

#include <algorithm>
#include <cstdint>
#include <cstdio>
#include <fstream>
#include <iostream>
#include <map>
#include <memory>
#include <stdexcept>
#include <string>
#include <thread>
#include <vector>

#include <nlohmann/json.hpp>

#include "log.hpp"
#include "snap7.h"

#ifndef SNAP7_REVISION
#define SNAP7_REVISION ""
#endif

namespace snap7_interop {
namespace {

using json = nlohmann::ordered_json;

// Exit codes of the organisation's interoperability standard.
constexpr int kOK = 0;
constexpr int kFail = 1;
constexpr int kUsage = 2;
constexpr int kUnsupported = 3;
constexpr int kTimeout = 4;
constexpr int kProtocol = 5;
constexpr int kConnection = 6;

// Word lengths Snap7 implements (DataSizeByte in s7_micro_client.cpp), of
// which snap7.h names only some.
constexpr int kWLChar = 0x03;
constexpr int kWLInt = 0x05;
constexpr int kWLDInt = 0x07;

struct UsageError : std::runtime_error {
  using std::runtime_error::runtime_error;
};

json Implementation() {
  return {{"name", "native"},
          {"adapterVersion", AdapterVersion()},
          {"upstream", "snap7"},
          {"upstreamVersion", std::string(SNAP7_REVISION).substr(0, 12)},
          {"upstreamRevision", SNAP7_REVISION},
          {"independentEngine", true}};
}

const std::vector<std::string> kOperations = {
    "run-fixture", "identity",   "state",      "protection",
    "blocks",      "block-list", "block-info", "szl"};

const std::vector<std::string> kServerCapabilities = {
    "access.read-only-enforce", "area.db",
    "area.inputs",              "area.markers",
    "area.outputs",             "operation.bit",
    "operation.block-list",     "operation.concurrent-read",
    "operation.multi-item",     "operation.pdu-negotiation",
    "operation.read",           "operation.reconnect",
    "operation.word-length",    "operation.write"};

struct Outcome {
  std::string name;
  int exit;
};

// Classify maps a Cli_* result to a normalized outcome: the low word is a
// socket error, bits 16..19 an ISO error, the rest a client error.
Outcome Classify(int err) {
  const auto e = static_cast<longword>(err);
  if (e == 0) return {"success", kOK};
  if (e & 0x0000FFFF) {
    const auto sock = e & 0x0000FFFF;
    if (sock == 10060 || sock == 110) return {"timeout", kTimeout};
    return {"transport-failure", kConnection};
  }
  if (e & 0x000F0000) {
    return e == errIsoInvalidPDU || e == errIsoInvalidDataSize
               ? Outcome{"protocol-failure", kProtocol}
               : Outcome{"transport-failure", kConnection};
  }
  switch (e) {
    case errCliAddressOutOfRange:
    case errCliItemNotAvailable:
      return {"address-out-of-range", kProtocol};
    case errCliFunNotAvailable:
      return {"unsupported", kProtocol};
    case errCliFunctionRefused:  // any code Snap7 has no name for
      return {"refused", kProtocol};
    case errCliJobTimeout:
      return {"timeout", kTimeout};
    case errCliInvalidParams:
    case errCliInvalidWordLen:
    case errCliTooManyItems:
    case errCliInvalidParamNumber:
    case errCliCannotChangeParam:
      return {"client-unsupported", kUnsupported};
    default:
      return {"protocol-failure", kProtocol};
  }
}

std::string NativeCode(int err) {
  char buf[16];
  std::snprintf(buf, sizeof(buf), "0x%08X", static_cast<unsigned>(err));
  return buf;
}

std::string ErrorText(int err) {
  char text[256] = {0};
  Cli_ErrorText(err, text, sizeof(text));
  return text;
}

// Note puts the outcome of a call, and its error when it failed, into doc.
int Note(json& doc, int err) {
  const Outcome o = Classify(err);
  doc["outcome"] = o.name;
  if (err != 0) {
    doc["error"] = ErrorText(err);
    doc["nativeError"] = NativeCode(err);
  }
  return o.exit;
}

std::string Hex(const uint8_t* p, size_t n) {
  static const char* digits = "0123456789abcdef";
  std::string out;
  out.reserve(n * 2);
  for (size_t i = 0; i < n; ++i) {
    out.push_back(digits[p[i] >> 4]);
    out.push_back(digits[p[i] & 0x0F]);
  }
  return out;
}

std::vector<uint8_t> UnHex(const std::string& s) {
  std::vector<uint8_t> out;
  std::string digits;
  for (char c : s) {
    if (c != ' ') digits.push_back(c);
  }
  if (digits.size() % 2 != 0) throw std::runtime_error("odd hex payload");
  for (size_t i = 0; i < digits.size(); i += 2) {
    out.push_back(
        static_cast<uint8_t>(std::stoi(digits.substr(i, 2), nullptr, 16)));
  }
  return out;
}

struct Target {
  std::string host;
  std::string address;  // Snap7 takes a dotted IPv4 address, no name
  int port = 102;
  int rack = 0;
  int slot = 2;
  int pdu = 480;
  int timeout_ms = 5000;
};

std::string Resolve(const std::string& host) {
  addrinfo hints{};
  hints.ai_family = AF_INET;
  hints.ai_socktype = SOCK_STREAM;
  addrinfo* res = nullptr;
  if (getaddrinfo(host.c_str(), nullptr, &hints, &res) != 0 || res == nullptr) {
    return "";
  }
  char buf[INET_ADDRSTRLEN] = {0};
  inet_ntop(AF_INET, &reinterpret_cast<sockaddr_in*>(res->ai_addr)->sin_addr,
            buf, sizeof(buf));
  freeaddrinfo(res);
  return buf;
}

// Session owns one Snap7 client object.
class Session {
 public:
  explicit Session(const Target& t) : t_(t), cli_(Cli_Create()) {}
  ~Session() {
    Cli_Disconnect(cli_);
    Cli_Destroy(&cli_);
  }
  Session(const Session&) = delete;
  Session& operator=(const Session&) = delete;

  int Connect(int pdu) {
    uint16_t port = static_cast<uint16_t>(t_.port);
    int32_t timeout = t_.timeout_ms;
    int32_t request = pdu;
    if (int err = Cli_SetParam(cli_, p_u16_RemotePort, &port)) return err;
    if (int err = Cli_SetParam(cli_, p_i32_PingTimeout, &timeout)) return err;
    if (int err = Cli_SetParam(cli_, p_i32_SendTimeout, &timeout)) return err;
    if (int err = Cli_SetParam(cli_, p_i32_RecvTimeout, &timeout)) return err;
    if (int err = Cli_SetParam(cli_, p_i32_PDURequest, &request)) return err;
    return Cli_ConnectTo(cli_, t_.address.c_str(), t_.rack, t_.slot);
  }
  int Connect() { return Connect(t_.pdu); }

  int PDU() {
    int requested = 0;
    int negotiated = 0;
    Cli_GetPduLength(cli_, &requested, &negotiated);
    return negotiated;
  }
  S7Object cli() const { return cli_; }

 private:
  const Target& t_;
  S7Object cli_;
};

int AreaCode(const std::string& type) {
  if (type == "db") return S7AreaDB;
  if (type == "markers") return S7AreaMK;
  if (type == "inputs") return S7AreaPE;
  if (type == "outputs") return S7AreaPA;
  throw std::runtime_error("unknown area type " + type);
}

struct WordLength {
  int code;
  int size;
};

WordLength WordLengthOf(const json& m) {
  static const std::map<std::string, WordLength> table = {
      {"byte", {S7WLByte, 1}}, {"char", {kWLChar, 1}},
      {"word", {S7WLWord, 2}}, {"int", {kWLInt, 2}},
      {"dword", {S7WLDWord, 4}}, {"dint", {kWLDInt, 4}},
      {"real", {S7WLReal, 4}}};
  if (m.contains("bit")) return {S7WLBit, 1};
  return table.at(m.value("wordLen", "byte"));
}

// Access is one address of a fixture: a step, or an item of a multi-item step.
struct Access {
  int area = 0;
  int db = 0;
  WordLength wl{S7WLByte, 1};
  int start = 0;
  int amount = 0;
  std::vector<uint8_t> data;
};

Access AccessOf(const json& m, bool write) {
  Access a;
  a.area = AreaCode(m.at("area").at("type").get<std::string>());
  a.db = m.at("area").value("number", 0);
  a.wl = WordLengthOf(m);
  a.start = m.value("offset", 0);
  int length = m.value("length", 0);
  if (write) {
    a.data = UnHex(m.at("data").at("hex").get<std::string>());
    length = static_cast<int>(a.data.size());
  } else if (length == 0 && m.contains("result") && m["result"].is_object()) {
    // A read without a length asks for as many bytes as it expects.
    length = static_cast<int>(
        UnHex(m["result"].at("hex").get<std::string>()).size());
  }
  if (a.wl.code == S7WLBit) {
    a.start = a.start * 8 + m.at("bit").get<int>();
    a.amount = 1;
    if (write) a.data = {static_cast<uint8_t>(!a.data.empty() && a.data[0])};
  } else {
    a.amount = length / a.wl.size;
  }
  if (!write) {
    a.data.assign(static_cast<size_t>(std::max(a.amount * a.wl.size, 1)), 0);
  }
  return a;
}

void ReadStep(Session& s, const json& exp, json& step) {
  Access a = AccessOf(exp, false);
  const int err = Cli_ReadArea(s.cli(), a.area, a.db, a.start, a.amount,
                               a.wl.code, a.data.data());
  Note(step, err);
  if (err == 0) step["bytesHex"] = Hex(a.data.data(), a.data.size());
}

void WriteStep(Session& s, const json& exp, json& step) {
  Access a = AccessOf(exp, true);
  Note(step, Cli_WriteArea(s.cli(), a.area, a.db, a.start, a.amount, a.wl.code,
                           a.data.data()));
}

void MultiStep(Session& s, const json& exp, json& step, bool write) {
  std::vector<Access> access;
  for (const auto& it : exp.at("items")) access.push_back(AccessOf(it, write));
  std::vector<TS7DataItem> items(access.size());
  for (size_t i = 0; i < access.size(); ++i) {
    items[i].Area = access[i].area;
    items[i].WordLen = access[i].wl.code;
    items[i].Result = 0;
    items[i].DBNumber = access[i].db;
    items[i].Start = access[i].start;
    items[i].Amount = access[i].amount;
    items[i].pdata = access[i].data.data();
  }
  const int count = static_cast<int>(items.size());
  const int err = write ? Cli_WriteMultiVars(s.cli(), items.data(), count)
                        : Cli_ReadMultiVars(s.cli(), items.data(), count);
  Note(step, err);
  if (err != 0) return;
  step["items"] = json::array();
  for (size_t i = 0; i < items.size(); ++i) {
    json item;
    Note(item, items[i].Result);
    if (!write && items[i].Result == 0) {
      item["bytesHex"] = Hex(access[i].data.data(), access[i].data.size());
    }
    step["items"].push_back(item);
  }
}

void ConcurrentStep(const Target& t, const json& exp, json& step) {
  const int clients = std::max(exp.value("clients", 2), 2);
  std::vector<json> seen(static_cast<size_t>(clients));
  std::vector<std::thread> threads;
  threads.reserve(seen.size());
  for (auto& one : seen) {
    threads.emplace_back([&t, &exp, &one] {
      try {
        Session s(t);
        if (int err = s.Connect()) {
          Note(one, err);
          return;
        }
        ReadStep(s, exp, one);
      } catch (const std::exception& ex) {
        one["outcome"] = "client-failure";
        one["error"] = ex.what();
      }
    });
  }
  for (auto& th : threads) th.join();
  step["outcome"] = "success";
  for (const auto& one : seen) {
    if (one.at("outcome") != "success") {
      step["outcome"] = one.at("outcome");
      break;
    }
  }
  step["clients"] = seen;
}

json BlockCounts(const TS7BlocksList& l) {
  return {{"OB", l.OBCount},   {"FB", l.FBCount},   {"FC", l.FCCount},
          {"DB", l.DBCount},   {"SFB", l.SFBCount}, {"SFC", l.SFCCount},
          {"SDB", l.SDBCount}};
}

int RunFixture(const Target& t, const std::string& path, json& doc) {
  std::ifstream in(path);
  if (!in) throw UsageError("cannot open fixture " + path);
  json fx;
  in >> fx;
  if (fx.value("format", "") != "snap-interop-compiled-fixture" ||
      fx.value("formatVersion", "") != "1.0.0") {
    throw UsageError("unsupported compiled fixture " + path);
  }
  Target target = t;
  target.rack = fx.at("server").value("rack", t.rack);
  target.slot = fx.at("server").value("slot", t.slot);
  doc["target"]["rack"] = target.rack;
  doc["target"]["slot"] = target.slot;

  auto session = std::make_unique<Session>(target);
  if (int err = session->Connect()) return Note(doc, err);
  doc["pduSize"] = session->PDU();
  json steps = json::array();
  int index = 0;
  for (const auto& exp : fx.at("expectations")) {
    const std::string op = exp.at("operation").get<std::string>();
    json step = {{"index", index++}, {"operation", op}};
    if (op == "read" || op == "final-state" || op == "rejected-read") {
      ReadStep(*session, exp, step);
    } else if (op == "write" || op == "rejected-write") {
      WriteStep(*session, exp, step);
    } else if (op == "multi-read" || op == "multi-write") {
      MultiStep(*session, exp, step, op == "multi-write");
    } else if (op == "reconnect") {
      session = std::make_unique<Session>(target);
      Note(step, session->Connect());
    } else if (op == "concurrent-read") {
      ConcurrentStep(target, exp, step);
    } else if (op == "negotiate") {
      Session own(target);
      const int err = own.Connect(exp.at("pduSize").get<int>());
      Note(step, err);
      if (err == 0) step["pduSize"] = own.PDU();
    } else if (op == "list-blocks") {
      TS7BlocksList list{};
      const int err = Cli_ListBlocks(session->cli(), &list);
      Note(step, err);
      if (err == 0) step["blockCounts"] = BlockCounts(list);
    } else {
      step["outcome"] = "client-unsupported";
      step["error"] = "unknown fixture operation";
    }
    steps.push_back(step);
  }
  doc["outcome"] = "success";
  doc["result"] = {{"fixture", fx.at("fixture").at("id")}, {"steps", steps}};
  return kOK;
}

const std::map<std::string, int> kBlockTypes = {
    {"OB", Block_OB},   {"DB", Block_DB}, {"SDB", Block_SDB}, {"FC", Block_FC},
    {"SFC", Block_SFC}, {"FB", Block_FB}, {"SFB", Block_SFB}};

std::string Text(const char* s) { return s; }

// Refused notes a failed engineering operation. What the PLC refused is
// "refused", whatever the code: the outcomes of a step name what is wrong with
// an address, and a block or an SZL has none. nativeError keeps the code.
int Refused(json& doc, int err) {
  const int code = Note(doc, err);
  switch (static_cast<longword>(err)) {
    case errCliAddressOutOfRange:
    case errCliItemNotAvailable:
    case errCliFunNotAvailable:
    case errCliFunctionRefused:
    case errCliInvalidValue:
    case errCliNeedPassword:
      doc["outcome"] = "refused";
  }
  return code;
}

int Engineering(Session& s, const std::string& op,
                const std::map<std::string, std::string>& opt, json& doc) {
  const auto need = [&opt](const std::string& key) {
    const auto it = opt.find(key);
    if (it == opt.end()) throw UsageError("--" + key + " is required");
    return it->second;
  };
  const auto number = [&need](const std::string& key) {
    const std::string v = need(key);
    size_t used = 0;
    long n = -1;
    try {
      n = std::stol(v, &used, 0);
    } catch (const std::exception&) {
      used = 0;
    }
    if (used != v.size() || n < 0 || n > 65535) {
      throw UsageError("--" + key + " is not a number from 0 to 65535");
    }
    return static_cast<int>(n);
  };
  const auto block_type = [&need] {
    const auto it = kBlockTypes.find(need("type"));
    if (it == kBlockTypes.end()) throw UsageError("unknown block type");
    return it->second;
  };

  if (op == "identity") {
    TS7OrderCode order{};
    if (int err = Cli_GetOrderCode(s.cli(), &order)) return Refused(doc, err);
    TS7CpuInfo cpu{};
    if (int err = Cli_GetCpuInfo(s.cli(), &cpu)) return Refused(doc, err);
    doc["result"] = {
        {"orderCode", Text(order.Code)},
        {"version", std::to_string(order.V1) + "." + std::to_string(order.V2) +
                        "." + std::to_string(order.V3)},
        {"moduleTypeName", Text(cpu.ModuleTypeName)},
        {"serialNumber", Text(cpu.SerialNumber)},
        {"systemName", Text(cpu.ASName)},
        {"copyright", Text(cpu.Copyright)},
        {"moduleName", Text(cpu.ModuleName)}};
  } else if (op == "state") {
    int status = 0;
    if (int err = Cli_GetPlcStatus(s.cli(), &status)) return Refused(doc, err);
    doc["result"] = {{"state", status == S7CpuStatusRun    ? "run"
                               : status == S7CpuStatusStop ? "stop"
                                                           : "unknown"}};
  } else if (op == "protection") {
    TS7Protection p{};
    if (int err = Cli_GetProtection(s.cli(), &p)) return Refused(doc, err);
    doc["result"] = {{"levelSelector", p.sch_schal},
                     {"levelParameter", p.sch_par},
                     {"levelValid", p.sch_rel},
                     {"modeSelector", p.bart_sch},
                     {"startupSwitch", p.anl_sch}};
  } else if (op == "blocks") {
    TS7BlocksList list{};
    if (int err = Cli_ListBlocks(s.cli(), &list)) return Refused(doc, err);
    doc["result"] = {{"counts", BlockCounts(list)}};
  } else if (op == "block-list") {
    const int type = block_type();
    std::vector<word> numbers(0x2000);
    int count = static_cast<int>(numbers.size());
    if (int err = Cli_ListBlocksOfType(
            s.cli(), type, reinterpret_cast<TS7BlocksOfType*>(numbers.data()),
            &count)) {
      return Refused(doc, err);
    }
    numbers.resize(static_cast<size_t>(count));
    std::sort(numbers.begin(), numbers.end());
    doc["result"] = {{"type", need("type")}, {"numbers", numbers}};
  } else if (op == "block-info") {
    TS7BlockInfo info{};
    const int type = block_type();
    const int block = number("number");
    if (int err = Cli_GetAgBlockInfo(s.cli(), type, block, &info)) {
      return Refused(doc, err);
    }
    doc["result"] = {{"type", need("type")},
                     {"number", info.BlkNumber},
                     {"language", info.BlkLang},
                     {"flags", info.BlkFlags},
                     {"mc7Size", info.MC7Size},
                     {"loadSize", info.LoadSize},
                     {"localData", info.LocalData},
                     {"sbbLength", info.SBBLength},
                     {"checksum", info.CheckSum},
                     {"version", info.Version},
                     {"codeDate", Text(info.CodeDate)},
                     {"interfaceDate", Text(info.IntfDate)},
                     {"author", Text(info.Author)},
                     {"family", Text(info.Family)},
                     {"header", Text(info.Header)}};
  } else if (op == "szl") {
    TS7SZL szl{};
    const int id = number("id");
    const int index = opt.count("index") ? number("index") : 0;
    int size = sizeof(szl);
    if (int err = Cli_ReadSZL(s.cli(), id, index, &szl, &size)) {
      return Refused(doc, err);
    }
    const size_t want = static_cast<size_t>(szl.Header.LENTHDR) *
                        static_cast<size_t>(szl.Header.N_DR);
    const size_t have = size > 4 ? static_cast<size_t>(size) - 4 : 0;
    doc["result"] = {{"id", id},
                     {"index", index},
                     {"recordLength", szl.Header.LENTHDR},
                     {"recordCount", szl.Header.N_DR},
                     {"dataHex", Hex(szl.Data, std::min(want, have))}};
  }
  doc["outcome"] = "success";
  return kOK;
}

std::map<std::string, std::string> Options(int argc, char** argv, int from) {
  static const std::vector<std::string> known = {
      "host", "port",    "rack", "slot",   "pdu", "timeout-ms",
      "id",   "fixture", "type", "number", "index"};
  std::map<std::string, std::string> opt;
  for (int i = from; i < argc; i += 2) {
    const std::string key = argv[i];
    if (key.rfind("--", 0) != 0 || i + 1 >= argc ||
        std::find(known.begin(), known.end(), key.substr(2)) == known.end()) {
      throw UsageError("unknown or incomplete option " + key);
    }
    opt[key.substr(2)] = argv[i + 1];
  }
  return opt;
}

int IntOption(const std::map<std::string, std::string>& opt,
              const std::string& key, int fallback, int low, int high) {
  const auto it = opt.find(key);
  if (it == opt.end()) return fallback;
  size_t used = 0;
  int v = low - 1;
  try {
    v = std::stoi(it->second, &used);
  } catch (const std::exception&) {
    used = 0;
  }
  if (used != it->second.size() || v < low || v > high) {
    throw UsageError("--" + key + " is out of range");
  }
  return v;
}

int Client(int argc, char** argv) {
  if (argc < 3 || std::find(kOperations.begin(), kOperations.end(),
                            std::string(argv[2])) == kOperations.end()) {
    throw UsageError("client needs an operation");
  }
  const std::string op = argv[2];
  const auto opt = Options(argc, argv, 3);
  if (!opt.count("host")) throw UsageError("--host is required");
  if (op == "run-fixture" && !opt.count("fixture")) {
    throw UsageError("--fixture is required");
  }
  Target t;
  t.host = opt.at("host");
  t.port = IntOption(opt, "port", 102, 1, 65535);
  t.rack = IntOption(opt, "rack", 0, 0, 7);
  t.slot = IntOption(opt, "slot", 2, 0, 31);
  t.pdu = IntOption(opt, "pdu", 480, 240, 960);
  t.timeout_ms = IntOption(opt, "timeout-ms", 5000, 1, 600000);

  json doc = {{"schemaVersion", "1.0"},
              {"document", "client-result"},
              {"implementation", Implementation()},
              {"operation", op},
              {"target",
               {{"host", t.host},
                {"port", t.port},
                {"rack", t.rack},
                {"slot", t.slot}}}};
  int code = kOK;
  t.address = Resolve(t.host);
  if (t.address.empty()) {
    doc["outcome"] = "transport-failure";
    doc["error"] = "cannot resolve the host to an IPv4 address";
    code = kConnection;
  } else if (op == "run-fixture") {
    code = RunFixture(t, opt.at("fixture"), doc);
  } else {
    Session s(t);
    if (int err = s.Connect()) {
      code = Note(doc, err);
    } else {
      doc["pduSize"] = s.PDU();
      code = Engineering(s, op, opt, doc);
    }
  }
  // A string of a PLC need not be UTF-8: replace what is not.
  std::cout << doc.dump(2, ' ', false, json::error_handler_t::replace) << "\n";
  return code;
}

}  // namespace

int RunCommand(int argc, char** argv) {
  const std::string command = argv[1];
  try {
    if (command == "version" && argc == 2) {
      std::cout << Implementation().dump(2) << "\n";
      return kOK;
    }
    if (command == "print-capabilities" && argc == 2) {
      const json doc = {{"schemaVersion", "1.0"},
                        {"document", "capabilities"},
                        {"implementation", Implementation()},
                        {"roles", {"server", "client"}},
                        {"server", kServerCapabilities},
                        {"client",
                         {"area.db", "area.inputs", "area.markers",
                          "area.outputs", "operation.bit",
                          "operation.block-list", "operation.concurrent-read",
                          "operation.multi-item", "operation.pdu-negotiation",
                          "operation.read", "operation.reconnect",
                          "operation.word-length", "operation.write"}},
                        {"clientOperations", kOperations}};
      std::cout << doc.dump(2) << "\n";
      return kOK;
    }
    if (command == "client") return Client(argc, argv);
    throw UsageError("unknown command " + command);
  } catch (const UsageError& ex) {
    std::cerr << ex.what()
              << "\nusage: s7comm-interop-native [version | print-capabilities"
                 " | client <operation> --host HOST [options]]\n";
    return kUsage;
  } catch (const std::exception& ex) {
    std::cerr << ex.what() << "\n";
    return kFail;
  }
}

}  // namespace snap7_interop
