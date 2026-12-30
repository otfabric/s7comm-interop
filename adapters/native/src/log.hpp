#pragma once

#include <string>

namespace snap7_interop {

// AdapterVersion is the version of this adapter, not of Snap7.
const char* AdapterVersion();

void LogJSON(const std::string& level,
             const std::string& event,
             const std::string& fixture_id,
             const std::string& fields_json_object = "{}");

}  // namespace snap7_interop
