#![cfg_attr(windows, windows_subsystem = "windows")]

fn main() {
    std::process::exit(pipit_tool_adapters::run(
        pipit_core::external_tools::ToolId::Securecrt,
    ));
}
