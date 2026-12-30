#pragma once

namespace snap7_interop {

// The commands of the client role (docs/CONTAINER_CONTRACT.md, contract 1.2):
// version, print-capabilities and client <operation>. Returns the exit code.
int RunCommand(int argc, char** argv);

}  // namespace snap7_interop
