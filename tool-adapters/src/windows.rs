use std::os::windows::process::CommandExt;
use std::process::{Command, Stdio};
use std::time::Duration;

use pipit_core::external_tools::{ExternalToolRequest, TOOL_COMMUNICATION_VERSION, ToolResult};
use pipit_plugin_ipc::windows::Endpoint;
use pipit_plugin_ipc::{
    HandoffError, PeerHello, PeerRole, ServerHello, now_ms, read_frame, write_frame,
    write_frame_bytes,
};
use tokio::net::windows::named_pipe::NamedPipeClient;
use windows_sys::Win32::System::Threading::CREATE_NO_WINDOW;

const START_TIMEOUT: Duration = Duration::from_secs(20);
const HANDSHAKE_TIMEOUT: Duration = Duration::from_secs(10);

pub async fn handoff(mut request: ExternalToolRequest) -> Result<ToolResult, HandoffError> {
    let executable = std::env::current_exe().map_err(|_| HandoffError::Unavailable)?;
    let layout = crate::validate_plugin_state(request.tool_id, &executable)?;
    let endpoint = Endpoint::new(&layout.main_executable)?;
    let mut pipe = connect_or_start(&endpoint).await?;
    // A fake local pipe can never receive the credential-bearing frame.
    let _workbench = endpoint.verify_server(&pipe)?;
    write_frame(
        &mut pipe,
        &PeerHello {
            communication_version: TOOL_COMMUNICATION_VERSION,
            request_id: request.request_id,
            role: PeerRole::Tool(request.tool_id),
        },
    )
    .await?;
    let hello: ServerHello = tokio::time::timeout(HANDSHAKE_TIMEOUT, read_frame(&mut pipe, 1024))
        .await
        .map_err(|_| HandoffError::Timeout)??;
    if !hello.accepted || hello.communication_version != TOOL_COMMUNICATION_VERSION {
        return Err(HandoffError::ProtocolMismatch);
    }
    request
        .validate(now_ms())
        .map_err(|_| HandoffError::InvalidRequest)?;
    let bytes = request
        .encode_wire()
        .map_err(|_| HandoffError::InvalidRequest)?;
    write_frame_bytes(&mut pipe, &bytes).await?;
    drop(bytes);
    request.clear_credential();
    // The server enforces the consent deadline. After consent, the caller follows
    // its own session until completion; EOF or process exit remains a failure.
    let result: ToolResult = read_frame(&mut pipe, 1024).await?;
    result
        .validate()
        .map_err(|_| HandoffError::InvalidRequest)?;
    if result.request_id != request.request_id {
        return Err(HandoffError::InvalidRequest);
    }
    Ok(result)
}

async fn connect_or_start(endpoint: &Endpoint) -> Result<NamedPipeClient, HandoffError> {
    if let Ok(pipe) = endpoint.open_client() {
        endpoint.verify_server(&pipe)?;
        return Ok(pipe);
    }
    // This mutex is separate from the workbench's lifetime mutex. Only one cold
    // launcher may spawn the bound app; concurrent callers wait for its endpoint.
    let launch = endpoint.acquire_launch(START_TIMEOUT)?;
    if let Ok(pipe) = endpoint.open_client() {
        endpoint.verify_server(&pipe)?;
        return Ok(pipe);
    }
    if let Some(instance) = endpoint.acquire_instance()? {
        drop(instance);
        Command::new(&endpoint.main_path)
            .arg("--external-tool-workbench")
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .creation_flags(CREATE_NO_WINDOW)
            .spawn()
            .map_err(|_| HandoffError::Unavailable)?;
    }
    let deadline = tokio::time::Instant::now() + START_TIMEOUT;
    loop {
        if let Ok(pipe) = endpoint.open_client() {
            endpoint.verify_server(&pipe)?;
            drop(launch);
            return Ok(pipe);
        }
        if tokio::time::Instant::now() >= deadline {
            return Err(HandoffError::Timeout);
        }
        tokio::time::sleep(Duration::from_millis(25)).await;
    }
}
