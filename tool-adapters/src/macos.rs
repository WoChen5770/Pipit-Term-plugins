use std::process::{Command, Stdio};
use std::time::Duration;

use pipit_core::external_tools::{ExternalToolRequest, TOOL_COMMUNICATION_VERSION, ToolResult};
use pipit_plugin_ipc::macos::Endpoint;
use pipit_plugin_ipc::{
    HandoffError, PeerHello, PeerRole, ServerHello, now_ms, read_frame, write_frame,
    write_frame_bytes,
};
use tokio::net::UnixStream;

const START_TIMEOUT: Duration = Duration::from_secs(20);
const HANDSHAKE_TIMEOUT: Duration = Duration::from_secs(10);

pub async fn handoff(mut request: ExternalToolRequest) -> Result<ToolResult, HandoffError> {
    let executable = std::env::current_exe().map_err(|_| HandoffError::Unavailable)?;
    let layout = crate::validate_plugin_state(request.tool_id, &executable)?;
    let endpoint = Endpoint::new(&layout.main_executable)?;
    let mut stream = connect_or_start(&endpoint).await?;
    let _workbench = endpoint.verify_server(&stream)?;
    write_frame(
        &mut stream,
        &PeerHello {
            communication_version: TOOL_COMMUNICATION_VERSION,
            request_id: request.request_id,
            role: PeerRole::Tool(request.tool_id),
        },
    )
    .await?;
    let hello: ServerHello = tokio::time::timeout(HANDSHAKE_TIMEOUT, read_frame(&mut stream, 1024))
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
    write_frame_bytes(&mut stream, &bytes).await?;
    drop(bytes);
    request.clear_credential();
    let result: ToolResult = read_frame(&mut stream, 1024).await?;
    result
        .validate()
        .map_err(|_| HandoffError::InvalidRequest)?;
    if result.request_id != request.request_id {
        return Err(HandoffError::InvalidRequest);
    }
    Ok(result)
}

async fn connect_or_start(endpoint: &Endpoint) -> Result<UnixStream, HandoffError> {
    if let Ok(stream) = endpoint.open_client().await {
        endpoint.verify_server(&stream)?;
        return Ok(stream);
    }
    let launch = endpoint.acquire_launch(START_TIMEOUT)?;
    if let Ok(stream) = endpoint.open_client().await {
        endpoint.verify_server(&stream)?;
        return Ok(stream);
    }
    if let Some(instance) = endpoint.acquire_instance()? {
        drop(instance);
        Command::new(&endpoint.main_path)
            .arg("--external-tool-workbench")
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .spawn()
            .map_err(|_| HandoffError::Unavailable)?;
    }
    let deadline = tokio::time::Instant::now() + START_TIMEOUT;
    loop {
        if let Ok(stream) = endpoint.open_client().await {
            endpoint.verify_server(&stream)?;
            drop(launch);
            return Ok(stream);
        }
        if tokio::time::Instant::now() >= deadline {
            return Err(HandoffError::Timeout);
        }
        tokio::time::sleep(Duration::from_millis(25)).await;
    }
}
