use std::env;
use std::fs;
use std::path::PathBuf;

const VERSION_ENV: &str = "PIPIT_PLUGIN_VERSION";
const DEFAULT_VERSION: &str = "0.1.0";
const TARGETS: [(&str, &str); 6] = [
    ("pipit-xshell", "xshell"),
    ("pipit-putty", "putty"),
    ("pipit-winscp", "winscp"),
    ("pipit-filezilla", "filezilla"),
    ("pipit-xftp", "xftp"),
    ("pipit-securecrt", "securecrt"),
];

fn main() {
    println!("cargo:rerun-if-env-changed={VERSION_ENV}");
    let version = env::var(VERSION_ENV).unwrap_or_else(|_| DEFAULT_VERSION.to_owned());
    let (major, minor, patch) = version_parts(&version);
    let numeric = format!("{major},{minor},{patch},0");
    let dotted = format!("{major}.{minor}.{patch}.0");
    for (_, tool) in TARGETS {
        println!("cargo:rerun-if-changed=resources/{tool}.rc");
    }
    if env::var("CARGO_CFG_TARGET_OS").as_deref() != Ok("windows") {
        return;
    }
    let out_dir = PathBuf::from(env::var("OUT_DIR").expect("OUT_DIR is set by Cargo"));
    for (binary, tool) in TARGETS {
        let template = fs::read_to_string(format!("resources/{tool}.rc"))
            .expect("adapter resource template is readable");
        let rendered = template
            .replace("@FILEVERSION@", &numeric)
            .replace("@FILEVERSION_STRING@", &dotted)
            .replace("@PRODUCTVERSION@", &version);
        let path = out_dir.join(format!("{tool}.rc"));
        fs::write(&path, rendered).expect("adapter resource is written");
        embed_resource::compile_for(&path, [binary], embed_resource::NONE)
            .manifest_required()
            .expect("adapter Windows version resource compiles");
    }
}

fn version_parts(version: &str) -> (u64, u64, u64) {
    let core = version
        .split(['-', '+'])
        .next()
        .expect("semantic version has a core");
    let mut parts = core.split('.');
    let parse = |value: Option<&str>| -> u64 {
        value
            .filter(|part| !part.is_empty() && part.bytes().all(|byte| byte.is_ascii_digit()))
            .and_then(|part| part.parse::<u64>().ok())
            .map(|value| value.min(u16::MAX as u64))
            .expect("PIPIT_PLUGIN_VERSION must be a semantic version")
    };
    let result = (
        parse(parts.next()),
        parse(parts.next()),
        parse(parts.next()),
    );
    if parts.next().is_some() {
        panic!("PIPIT_PLUGIN_VERSION must be a semantic version");
    }
    result
}
