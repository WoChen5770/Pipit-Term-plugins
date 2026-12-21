//! Strict client arguments live only in these independently built processes.

pub mod args;
#[cfg(target_os = "macos")]
mod macos;
#[cfg(windows)]
mod windows;

#[cfg(any(windows, target_os = "macos", test))]
use std::path::Path;

use pipit_core::external_tools::{ToolId, ToolResultCode};
#[cfg(test)]
use pipit_plugin_ipc::APP_EXECUTABLE_NAME;
#[cfg(any(windows, target_os = "macos", test))]
use pipit_plugin_ipc::{
    HandoffError, ToolLayout, read_plugin_state, tool_layout_from_executable,
};
use zeroize::{Zeroize, Zeroizing};

/// Validate the fixed installation layout and enabled state before any local
/// connection or cold start. Unreadable state is never treated as enabled.
#[cfg(any(windows, target_os = "macos", test))]
pub(crate) fn validate_plugin_state(
    tool: ToolId,
    executable: &Path,
) -> Result<ToolLayout, HandoffError> {
    let layout = tool_layout_from_executable(tool, executable)?;
    let state = read_plugin_state(&layout.state_path).map_err(|_| HandoffError::PluginUnavailable)?;
    if !state.enabled {
        return Err(HandoffError::PluginUnavailable);
    }
    if !layout.main_executable.is_file() {
        return Err(HandoffError::Unavailable);
    }
    Ok(layout)
}

/// No raw arguments are forwarded, logged, or included in an error.
pub fn run(tool: ToolId) -> i32 {
    let mut arguments = Zeroizing::new(Vec::new());
    for argument in std::env::args_os().skip(1) {
        match argument.into_string() {
            Ok(argument) => arguments.push(argument),
            Err(_) => {
                eprintln!("{}", ToolResultCode::InvalidRequest.message());
                return ToolResultCode::InvalidRequest.exit_code();
            }
        }
    }
    let request = args::parse_args(tool, &arguments);
    arguments.zeroize();
    let request = match request {
        Ok(request) => request,
        Err(error) => {
            eprintln!("{error}");
            return ToolResultCode::InvalidRequest.exit_code();
        }
    };
    #[cfg(any(windows, target_os = "macos"))]
    {
        let runtime = match tokio::runtime::Builder::new_multi_thread()
            .worker_threads(2)
            .enable_all()
            .build()
        {
            Ok(runtime) => runtime,
            Err(_) => {
                eprintln!("{}", ToolResultCode::DeliveryFailed.message());
                return ToolResultCode::DeliveryFailed.exit_code();
            }
        };
        #[cfg(windows)]
        let outcome = runtime.block_on(windows::handoff(request));
        #[cfg(target_os = "macos")]
        let outcome = runtime.block_on(macos::handoff(request));
        match outcome {
            Ok(result) => {
                if result.code != ToolResultCode::Completed {
                    eprintln!("{}", result.code.message());
                }
                result.code.exit_code()
            }
            Err(error) => {
                eprintln!("{error}");
                ToolResultCode::DeliveryFailed.exit_code()
            }
        }
    }
    #[cfg(not(any(windows, target_os = "macos")))]
    {
        drop(request);
        eprintln!("The external tool adapter runtime is not available in this build.");
        ToolResultCode::DeliveryFailed.exit_code()
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;

    struct Fixture(std::path::PathBuf);

    impl Fixture {
        fn new(label: &str) -> Self {
            let nonce = std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .unwrap()
                .as_nanos();
            let base = fs::canonicalize(std::env::temp_dir()).unwrap();
            let root = base.join(format!(
                "pipit-adapter-{label}-{}-{nonce}",
                std::process::id(),
            ));
            fs::create_dir_all(root.join("plugins").join("putty")).unwrap();
            fs::write(root.join(APP_EXECUTABLE_NAME), b"fixture").unwrap();
            fs::write(
                root.join("plugins")
                    .join("putty")
                    .join(ToolId::Putty.executable_name()),
                b"fixture",
            )
            .unwrap();
            Self(root)
        }

        fn executable(&self) -> std::path::PathBuf {
            self.0
                .join("plugins")
                .join("putty")
                .join(ToolId::Putty.executable_name())
        }

        fn state(&self, value: &str) {
            fs::write(
                self.0.join("plugins").join("putty").join("state.json"),
                value,
            )
            .unwrap();
        }
    }

    impl Drop for Fixture {
        fn drop(&mut self) {
            let _ = fs::remove_dir_all(&self.0);
        }
    }

    #[test]
    fn startup_requires_an_explicit_enabled_state_under_the_install_layout() {
        let fixture = Fixture::new("enabled");
        fixture.state(r#"{"schema_version":1,"enabled":true}"#);
        let layout = validate_plugin_state(ToolId::Putty, &fixture.executable()).unwrap();
        assert_eq!(
            layout.main_executable,
            fixture.0.join(APP_EXECUTABLE_NAME)
        );
    }

    #[test]
    fn disabled_missing_and_corrupt_state_fail_before_launch_with_safe_errors() {
        let fixture = Fixture::new("disabled");
        for state in [
            r#"{"schema_version":1,"enabled":false}"#,
            r#"{"schema_version":1,"enabled":true"#,
            r#"{"schema_version":2,"enabled":true}"#,
        ] {
            fixture.state(state);
            let error = validate_plugin_state(ToolId::Putty, &fixture.executable()).unwrap_err();
            assert_eq!(error, HandoffError::PluginUnavailable);
            let message = error.to_string();
            assert!(message.contains("Plugin Management"));
            assert!(!message.contains("fixture"));
        }
        fs::remove_file(fixture.0.join("plugins").join("putty").join("state.json")).unwrap();
        assert_eq!(
            validate_plugin_state(ToolId::Putty, &fixture.executable()).unwrap_err(),
            HandoffError::PluginUnavailable
        );
    }
}
