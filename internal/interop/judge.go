package interop

import (
	"encoding/json"
	"errors"
	"fmt"
	"sort"
	"strings"

	"github.com/otfabric/s7comm-interop/internal/s7client"
)

// OutcomeClientUnsupported is what a client adapter reports for a step its
// library has no way to do (docs/CONTAINER_CONTRACT.md).
const OutcomeClientUnsupported s7client.Outcome = "client-unsupported"

// Observed is the document of a client adapter's `client run-fixture`: what a
// third-party client saw, without a judgement.
type Observed struct {
	SchemaVersion  string `json:"schemaVersion"`
	Document       string `json:"document"`
	Operation      string `json:"operation"`
	Implementation struct {
		Name              string `json:"name"`
		Upstream          string `json:"upstream"`
		UpstreamVersion   string `json:"upstreamVersion"`
		UpstreamRevision  string `json:"upstreamRevision,omitempty"`
		IndependentEngine bool   `json:"independentEngine"`
	} `json:"implementation"`
	Outcome s7client.Outcome `json:"outcome"`
	Error   string           `json:"error"`
	Result  struct {
		Fixture string         `json:"fixture"`
		Steps   []ObservedStep `json:"steps"`
	} `json:"result"`
}

// ObservedStep is what the client saw for one expectation.
type ObservedStep struct {
	Index       int              `json:"index"`
	Operation   string           `json:"operation"`
	Outcome     s7client.Outcome `json:"outcome"`
	BytesHex    string           `json:"bytesHex"`
	Error       string           `json:"error"`
	PDUSize     int              `json:"pduSize"`
	BlockCounts map[string]int   `json:"blockCounts"`
	Items       []ObservedStep   `json:"items"`
	Clients     []ObservedStep   `json:"clients"`
}

// Judgement compares a client's observations with a fixture's expectations.
type Judgement struct {
	Fixture string       `json:"fixture"`
	Client  string       `json:"client"`
	Server  string       `json:"server"`
	Status  string       `json:"status"` // pass, fail or unsupported
	Reason  string       `json:"reason,omitempty"`
	Steps   []StepResult `json:"steps"`
}

// ParseObserved reads and checks a client-result document of run-fixture.
func ParseObserved(raw []byte) (*Observed, error) {
	var obs Observed
	if err := json.Unmarshal(raw, &obs); err != nil {
		return nil, fmt.Errorf("client document: %w", err)
	}
	major, _, _ := strings.Cut(obs.SchemaVersion, ".")
	if obs.Document != "client-result" || major != "1" || obs.Operation != "run-fixture" {
		return nil, fmt.Errorf("client document: not a client-result 1.x of run-fixture (document %q, schemaVersion %q, operation %q)",
			obs.Document, obs.SchemaVersion, obs.Operation)
	}
	if obs.Implementation.Name == "" || obs.Outcome == "" {
		return nil, errors.New("client document: no implementation or no outcome")
	}
	return &obs, nil
}

// Judge compares obs with the expectations of fx.
//
// A step the client has no way to do is unsupported, never a pass, and then so
// is the fixture, unless another step fails. When that step was to change the
// server's memory, the steps after it have no known expectation and are not
// judged.
func Judge(fx *CompiledFixture, obs *Observed, server string) Judgement {
	out := Judgement{Fixture: fx.ID, Client: obs.Implementation.Name, Server: server, Status: "pass"}
	// The reason names every failing step: a waiver is for exactly this reason.
	fail := func(format string, args ...any) {
		if out.Status == "fail" {
			out.Reason += "; "
		}
		out.Status = "fail"
		out.Reason += fmt.Sprintf(format, args...)
	}
	if obs.Outcome != s7client.OutcomeSuccess {
		fail("the client did not run the fixture: %s: %s", obs.Outcome, obs.Error)
		return out
	}
	if obs.Result.Fixture != fx.ID {
		fail("the client ran fixture %q", obs.Result.Fixture)
		return out
	}
	if len(fx.Expectations) == 0 || len(obs.Result.Steps) != len(fx.Expectations) {
		fail("the client reports %d steps, the fixture has %d", len(obs.Result.Steps), len(fx.Expectations))
		return out
	}
	unsupported := ""
	for i, exp := range fx.Expectations {
		seen := obs.Result.Steps[i]
		if seen.Index != i || seen.Operation != exp.Operation {
			fail("step %d: the client reports step %d %s, want %s", i, seen.Index, seen.Operation, exp.Operation)
			return out
		}
		step := judgeStep(i, exp, seen)
		out.Steps = append(out.Steps, step)
		if step.Outcome == OutcomeClientUnsupported {
			if unsupported == "" {
				unsupported = fmt.Sprintf("step %d %s: %s", i, exp.Operation, step.Error)
			}
			if strings.Contains(exp.Operation, "write") {
				unsupported += "; the steps after it are not judged"
				break
			}
			continue
		}
		if !step.Pass {
			fail("step %d %s: got %s, want %s", i, exp.Operation, summary(step.Outcome, step.BytesHex), summary(step.WantOutcome, step.WantHex))
		}
	}
	if out.Status == "pass" && unsupported != "" {
		out.Status, out.Reason = "unsupported", unsupported
	}
	return out
}

func judgeStep(index int, exp Expectation, seen ObservedStep) StepResult {
	step := StepResult{Index: index, Operation: exp.Operation, AreaType: exp.AreaType, AreaNumber: exp.AreaNum,
		Offset: exp.Offset, Length: exp.Length, WantOutcome: exp.WantOutcome,
		Outcome: seen.Outcome, BytesHex: seen.BytesHex, Error: seen.Error}
	if exp.HasBytes {
		step.WantHex = fmt.Sprintf("%x", exp.WantBytes)
	}
	step.Pass = seen.Outcome == exp.WantOutcome && (!exp.HasBytes || seen.BytesHex == step.WantHex)
	ok := seen.Outcome == s7client.OutcomeSuccess
	switch exp.Operation {
	case "rejected-read", "rejected-write":
		step.Pass = step.Pass && !ok
	case "negotiate":
		step.WantHex = fmt.Sprintf("pdu=%d", exp.NegotiatedPDU)
		if ok {
			step.BytesHex = fmt.Sprintf("pdu=%d", seen.PDUSize)
		}
		step.Pass = step.Pass && step.BytesHex == step.WantHex
	case "list-blocks":
		step.WantHex = countSummary(exp.BlockCounts, exp.BlockCounts)
		if ok {
			step.BytesHex = countSummary(exp.BlockCounts, seen.BlockCounts)
		}
		step.Pass = step.Pass && step.BytesHex == step.WantHex
	case "concurrent-read":
		// One connection each: every client must have read the same bytes.
		want := max(exp.Clients, 2)
		step.Pass = seen.Outcome == exp.WantOutcome && len(seen.Clients) == want
		for _, c := range seen.Clients {
			step.BytesHex = c.BytesHex
			if c.Outcome != exp.WantOutcome || (exp.HasBytes && c.BytesHex != step.WantHex) || c.BytesHex != seen.Clients[0].BytesHex {
				step.Pass, step.Outcome, step.Error = false, c.Outcome, c.Error
				break
			}
		}
	case "multi-read", "multi-write":
		judgeItems(&step, exp, seen)
	}
	return step
}

func summary(o s7client.Outcome, hex string) string {
	if hex == "" {
		return string(o)
	}
	return string(o) + " " + hex
}

func judgeItems(step *StepResult, exp Expectation, seen ObservedStep) {
	want := make([]string, len(exp.Items))
	for i, it := range exp.Items {
		want[i] = itemSummary(it.WantOutcome, it.WantBytes, it.HasBytes)
	}
	step.WantHex = strings.Join(want, ";")
	if seen.Outcome != s7client.OutcomeSuccess {
		return
	}
	if len(seen.Items) != len(exp.Items) {
		step.Pass = false
		step.Error = fmt.Sprintf("the client reports %d items, the job has %d", len(seen.Items), len(exp.Items))
		return
	}
	got := make([]string, len(seen.Items))
	for i, r := range seen.Items {
		w := exp.Items[i]
		item := ItemStep{Outcome: r.Outcome, BytesHex: r.BytesHex, WantOutcome: w.WantOutcome}
		if w.HasBytes {
			item.WantHex = fmt.Sprintf("%x", w.WantBytes)
		}
		item.Pass = r.Outcome == w.WantOutcome && (!w.HasBytes || r.BytesHex == item.WantHex)
		got[i] = string(r.Outcome)
		if r.BytesHex != "" {
			got[i] += ":" + r.BytesHex
		}
		if !item.Pass && step.Pass {
			step.Pass, step.Outcome = false, r.Outcome
			step.Error = fmt.Sprintf("item %d: %s %s, want %s %s", i, r.Outcome, r.BytesHex, w.WantOutcome, item.WantHex)
		}
		step.Items = append(step.Items, item)
	}
	step.BytesHex = strings.Join(got, ";")
}

// countSummary writes counts for the block types of types, sorted. A type
// that counts does not have is "missing", never a zero.
func countSummary(types, counts map[string]int) string {
	names := make([]string, 0, len(types))
	for t := range types {
		names = append(names, t)
	}
	sort.Strings(names)
	for i, t := range names {
		if n, ok := counts[t]; ok {
			names[i] = fmt.Sprintf("%s=%d", t, n)
		} else {
			names[i] = t + "=missing"
		}
	}
	return strings.Join(names, ",")
}
