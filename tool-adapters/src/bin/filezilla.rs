fn main() {
    std::process::exit(pipit_tool_adapters::run(
        pipit_core::external_tools::ToolId::Filezilla,
    ));
}
