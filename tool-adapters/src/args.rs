//! A bounded client-specific argument subset. These parsers never look up saved
//! sessions, execute commands, resolve names, or fall back to another protocol.

use std::fmt;
use std::net::{Ipv4Addr, Ipv6Addr};

use pipit_core::external_tools::{
    ExternalToolRequest, ExternalToolValidationError, MAX_REQUEST_BYTES, TemporaryCredential,
    ToolId, ToolProtocol,
};
use pipit_core::now_ms;
use zeroize::Zeroizing;

const MAX_ARGUMENT_COUNT: usize = 32;
const MAX_ARGUMENT_BYTES: usize = 8192;

/// Error reasons contain no caller-supplied argument, URL, or credential.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ArgError {
    EmptyInput,
    TooManyArguments,
    ArgumentTooLarge,
    UnsupportedArgument,
    MissingValue,
    DuplicateArgument,
    ConflictingArgument,
    InvalidEndpoint,
    InvalidUsername,
    InvalidDisplayName,
    InvalidCredential,
    UnsupportedProtocol,
    UnsupportedLocation,
    AmbiguousEncoding,
    InvalidRequest,
}

impl fmt::Display for ArgError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(match self {
            Self::EmptyInput => "A tool connection target is required",
            Self::TooManyArguments => "Too many tool arguments",
            Self::ArgumentTooLarge => "Tool arguments exceed the supported size",
            Self::UnsupportedArgument => "An unsupported tool argument was rejected",
            Self::MissingValue => "A tool argument is missing its value",
            Self::DuplicateArgument => "A duplicate tool argument was rejected",
            Self::ConflictingArgument => "Conflicting tool connection arguments were rejected",
            Self::InvalidEndpoint => "The tool connection endpoint is invalid",
            Self::InvalidUsername => "The tool connection username is invalid",
            Self::InvalidDisplayName => "The tool display name is invalid",
            Self::InvalidCredential => "The temporary tool credential is invalid",
            Self::UnsupportedProtocol => "The requested tool protocol is not supported",
            Self::UnsupportedLocation => {
                "Remote paths, commands, and automatic transfers are not supported"
            }
            Self::AmbiguousEncoding => "Ambiguous tool URL encoding was rejected",
            Self::InvalidRequest => "The tool connection request is invalid",
        })
    }
}

impl std::error::Error for ArgError {}

pub fn parse_args(tool: ToolId, args: &[String]) -> Result<ExternalToolRequest, ArgError> {
    parse_args_at(tool, args, now_ms())
}

pub fn parse_args_at(
    tool: ToolId,
    args: &[String],
    now_ms: i64,
) -> Result<ExternalToolRequest, ArgError> {
    validate_argument_bounds(args)?;
    let (target, display_name) = match tool {
        ToolId::Xshell => parse_xshell(args)?,
        ToolId::Putty => (parse_putty(args)?, None),
        ToolId::Securecrt => parse_securecrt(args)?,
        ToolId::Winscp | ToolId::Filezilla => (parse_file_url(args, false)?, None),
        ToolId::Xftp => (parse_file_url(args, true)?, None),
    };
    let display_name = display_name.unwrap_or_else(|| {
        let host = if target.hostname.contains(':') {
            format!("[{}]", target.hostname)
        } else {
            target.hostname.clone()
        };
        format!("{} {host}:{}", tool.display_name(), target.port)
    });
    ExternalToolRequest::new(
        tool,
        target.hostname,
        target.port,
        target.username,
        display_name,
        target.credential,
        now_ms,
    )
    .map_err(map_validation_error)
}

fn validate_argument_bounds(args: &[String]) -> Result<(), ArgError> {
    if args.is_empty() {
        return Err(ArgError::EmptyInput);
    }
    if args.len() > MAX_ARGUMENT_COUNT {
        return Err(ArgError::TooManyArguments);
    }
    let mut total = 0usize;
    for arg in args {
        total = total
            .checked_add(arg.len())
            .ok_or(ArgError::ArgumentTooLarge)?;
        if arg.len() > MAX_ARGUMENT_BYTES || total > MAX_REQUEST_BYTES {
            return Err(ArgError::ArgumentTooLarge);
        }
        if arg.chars().any(char::is_control) {
            return Err(ArgError::UnsupportedArgument);
        }
    }
    Ok(())
}

struct ParsedTarget {
    hostname: String,
    port: u16,
    username: String,
    credential: Option<TemporaryCredential>,
    explicit_port: bool,
    explicit_username: bool,
}

fn parse_xshell(args: &[String]) -> Result<(ParsedTarget, Option<String>), ArgError> {
    let mut url = None;
    let mut display_name = None;
    let mut index = 0;
    while index < args.len() {
        match args[index].as_str() {
            "-url" => {
                if url.is_some() {
                    return Err(ArgError::DuplicateArgument);
                }
                url = Some(option_value(args, &mut index)?);
            }
            "-newtab" => {
                if display_name.is_some() {
                    return Err(ArgError::DuplicateArgument);
                }
                let value = option_value(args, &mut index)?;
                if value.is_empty() || value.len() > 256 || value.trim() != value {
                    return Err(ArgError::InvalidDisplayName);
                }
                display_name = Some(value.to_owned());
            }
            value if !value.starts_with('-') && value.contains("://") => {
                if url.is_some() {
                    return Err(ArgError::DuplicateArgument);
                }
                url = Some(value);
            }
            _ => return Err(ArgError::UnsupportedArgument),
        }
        index += 1;
    }
    let target = parse_url(url.ok_or(ArgError::EmptyInput)?, ToolProtocol::Ssh)?;
    Ok((target, display_name))
}

fn parse_putty(args: &[String]) -> Result<ParsedTarget, ArgError> {
    let mut target = None;
    let mut port = None;
    let mut username = None;
    let mut password = None;
    let mut ssh_flag = false;
    let mut index = 0;
    while index < args.len() {
        match args[index].as_str() {
            "-ssh" => {
                if ssh_flag {
                    return Err(ArgError::DuplicateArgument);
                }
                ssh_flag = true;
            }
            "-P" => {
                if port.is_some() {
                    return Err(ArgError::DuplicateArgument);
                }
                port = Some(parse_port(option_value(args, &mut index)?)?);
            }
            "-l" => {
                if username.is_some() {
                    return Err(ArgError::DuplicateArgument);
                }
                let value = option_value(args, &mut index)?;
                if value.is_empty() || value.starts_with('-') {
                    return Err(ArgError::InvalidUsername);
                }
                username = Some(value);
            }
            "-pw" => {
                if password.is_some() {
                    return Err(ArgError::DuplicateArgument);
                }
                // Plain argv values are opaque; percent decoding applies to URL
                // userinfo fields only. Never trim or reinterpret a password.
                password = Some(option_value(args, &mut index)?);
            }
            value if !value.starts_with('-') => {
                if target.is_some() {
                    return Err(ArgError::UnsupportedArgument);
                }
                target = Some(value);
            }
            _ => return Err(ArgError::UnsupportedArgument),
        }
        index += 1;
    }
    let target = target.ok_or(ArgError::EmptyInput)?;
    let mut target = if target.contains("://") {
        parse_url(target, ToolProtocol::Ssh)?
    } else {
        parse_authority(target, false)?
    };
    if let Some(port) = port {
        if target.explicit_port && target.port != port {
            return Err(ArgError::ConflictingArgument);
        }
        target.port = port;
    }
    if let Some(username) = username {
        if target.explicit_username && target.username != username {
            return Err(ArgError::ConflictingArgument);
        }
        target.username = username.to_owned();
    }
    if let Some(password) = password {
        if target.credential.is_some() {
            return Err(ArgError::ConflictingArgument);
        }
        target.credential = Some(TemporaryCredential::password(password.to_owned()));
    }
    Ok(target)
}

fn parse_securecrt(args: &[String]) -> Result<(ParsedTarget, Option<String>), ArgError> {
    let mut target = None;
    let mut port = None;
    let mut username = None;
    let mut password = None;
    let mut display_name = None;
    let mut ssh2_flag = false;
    let mut tab_flag = false;
    let mut index = 0;
    while index < args.len() {
        let current = args[index].as_str();
        match current.to_ascii_uppercase().as_str() {
            "/T" => {
                if tab_flag {
                    return Err(ArgError::DuplicateArgument);
                }
                tab_flag = true;
            }
            "/SSH2" => {
                if ssh2_flag {
                    return Err(ArgError::DuplicateArgument);
                }
                ssh2_flag = true;
            }
            "/N" => {
                if display_name.is_some() {
                    return Err(ArgError::DuplicateArgument);
                }
                let value = option_value(args, &mut index)?;
                if value.is_empty() || value.len() > 256 || value.trim() != value {
                    return Err(ArgError::InvalidDisplayName);
                }
                display_name = Some(value.to_owned());
            }
            "/P" => {
                if port.is_some() {
                    return Err(ArgError::DuplicateArgument);
                }
                port = Some(parse_port(option_value(args, &mut index)?)?);
            }
            "/L" => {
                if username.is_some() {
                    return Err(ArgError::DuplicateArgument);
                }
                let value = option_value(args, &mut index)?;
                if value.is_empty() || value.starts_with(['-', '/']) {
                    return Err(ArgError::InvalidUsername);
                }
                username = Some(value);
            }
            "/PASSWORD" => {
                if password.is_some() {
                    return Err(ArgError::DuplicateArgument);
                }
                password = Some(option_value(args, &mut index)?);
            }
            _ if !current.starts_with(['-', '/']) => {
                if target.is_some() {
                    return Err(ArgError::UnsupportedArgument);
                }
                target = Some(current);
            }
            _ => return Err(ArgError::UnsupportedArgument),
        }
        index += 1;
    }
    let target = target.ok_or(ArgError::EmptyInput)?;
    let mut target = if target.contains("://") {
        parse_url(target, ToolProtocol::Ssh)?
    } else {
        parse_authority(target, false)?
    };
    if let Some(port) = port {
        if target.explicit_port && target.port != port {
            return Err(ArgError::ConflictingArgument);
        }
        target.port = port;
    }
    if let Some(username) = username {
        if target.explicit_username && target.username != username {
            return Err(ArgError::ConflictingArgument);
        }
        target.username = username.to_owned();
    }
    if let Some(password) = password {
        if target.credential.is_some() {
            return Err(ArgError::ConflictingArgument);
        }
        target.credential = Some(TemporaryCredential::password(password.to_owned()));
    }
    Ok((target, display_name))
}

fn parse_file_url(args: &[String], xftp: bool) -> Result<ParsedTarget, ArgError> {
    let url = match args {
        [flag] if xftp && flag == "-newwin" => return Err(ArgError::MissingValue),
        [url] => url.as_str(),
        [flag, url] if xftp && flag == "-newwin" => url.as_str(),
        _ => return Err(ArgError::UnsupportedArgument),
    };
    if url.starts_with(['-', '/']) {
        return Err(ArgError::UnsupportedArgument);
    }
    parse_url(url, ToolProtocol::Sftp)
}

fn option_value<'a>(args: &'a [String], index: &mut usize) -> Result<&'a str, ArgError> {
    *index += 1;
    args.get(*index)
        .map(String::as_str)
        .ok_or(ArgError::MissingValue)
}

fn parse_url(url: &str, protocol: ToolProtocol) -> Result<ParsedTarget, ArgError> {
    if url.is_empty() || url.chars().any(char::is_whitespace) || url.contains('\\') {
        return Err(ArgError::InvalidEndpoint);
    }
    let (scheme, rest) = url.split_once("://").ok_or(ArgError::UnsupportedProtocol)?;
    if !scheme.eq_ignore_ascii_case(protocol.as_str()) {
        return Err(ArgError::UnsupportedProtocol);
    }
    if rest.contains(['?', '#']) {
        return Err(ArgError::UnsupportedLocation);
    }
    let (authority, path) = rest.split_once('/').unwrap_or((rest, ""));
    if !path.is_empty() {
        return Err(ArgError::UnsupportedLocation);
    }
    parse_authority(authority, true)
}

fn parse_authority(authority: &str, decode_userinfo: bool) -> Result<ParsedTarget, ArgError> {
    if authority.is_empty()
        || authority.trim() != authority
        || authority.chars().any(char::is_whitespace)
        || authority.contains(['/', '\\', '?', '#'])
    {
        return Err(ArgError::InvalidEndpoint);
    }
    let (userinfo, host_port) = if decode_userinfo {
        match authority.rsplit_once('@') {
            Some((userinfo, host_port)) => (Some(userinfo), host_port),
            None => (None, authority),
        }
    } else {
        match authority.split_once('@') {
            Some((userinfo, host_port)) if !host_port.contains('@') => (Some(userinfo), host_port),
            Some(_) => return Err(ArgError::InvalidEndpoint),
            None => (None, authority),
        }
    };
    let (hostname, port, explicit_port) = parse_host_port(host_port)?;
    let (username, credential) = match userinfo {
        Some(userinfo) if decode_userinfo => {
            let (username, password) = userinfo
                .split_once(':')
                .map_or((userinfo, None), |(username, password)| {
                    (username, Some(password))
                });
            // Allow bastion usernames containing `@` (e.g. `user@target_by_op:pass@gateway`),
            // while still rejecting ambiguous raw `@` inside the password field.
            if password.is_some_and(|raw| raw.contains('@')) {
                return Err(ArgError::InvalidEndpoint);
            }
            if username.is_empty() {
                return Err(ArgError::InvalidUsername);
            }
            let mut username = decode_once(username)?;
            let username = std::mem::take(&mut *username);
            let credential = match password {
                Some(password) => {
                    let mut password = decode_once(password)?;
                    Some(TemporaryCredential::password(std::mem::take(
                        &mut *password,
                    )))
                }
                None => None,
            };
            (username, credential)
        }
        Some(userinfo) => {
            if userinfo.is_empty() || userinfo.contains([':', '%']) || userinfo.starts_with('-') {
                return Err(ArgError::InvalidUsername);
            }
            (userinfo.to_owned(), None)
        }
        None => (String::new(), None),
    };
    Ok(ParsedTarget {
        hostname,
        port,
        username,
        credential,
        explicit_port,
        explicit_username: userinfo.is_some(),
    })
}

fn parse_host_port(host_port: &str) -> Result<(String, u16, bool), ArgError> {
    if host_port.is_empty() || host_port.contains('%') {
        return Err(ArgError::InvalidEndpoint);
    }
    if let Some(bracketed) = host_port.strip_prefix('[') {
        let (hostname, suffix) = bracketed.split_once(']').ok_or(ArgError::InvalidEndpoint)?;
        if hostname.parse::<Ipv6Addr>().is_err() && hostname.parse::<Ipv4Addr>().is_err() {
            return Err(ArgError::InvalidEndpoint);
        }
        let (port, explicit) = if suffix.is_empty() {
            (22, false)
        } else {
            (
                parse_port(suffix.strip_prefix(':').ok_or(ArgError::InvalidEndpoint)?)?,
                true,
            )
        };
        return Ok((hostname.to_owned(), port, explicit));
    }
    if host_port.contains(['[', ']']) {
        return Err(ArgError::InvalidEndpoint);
    }
    let (hostname, port, explicit) = match host_port.split_once(':') {
        Some((hostname, port)) => (hostname, parse_port(port)?, true),
        None => (host_port, 22, false),
    };
    if hostname.is_empty() {
        return Err(ArgError::InvalidEndpoint);
    }
    Ok((hostname.to_owned(), port, explicit))
}

fn parse_port(port: &str) -> Result<u16, ArgError> {
    if port.is_empty() || !port.bytes().all(|byte| byte.is_ascii_digit()) {
        return Err(ArgError::InvalidEndpoint);
    }
    port.parse::<u16>()
        .ok()
        .filter(|port| *port != 0)
        .ok_or(ArgError::InvalidEndpoint)
}

/// Decode exactly once inside an already separated field. A second plausible
/// escape is rejected rather than leaving ambiguous credentials for a consumer.
fn decode_once(value: &str) -> Result<Zeroizing<String>, ArgError> {
    let mut decoded = Zeroizing::new(Vec::with_capacity(value.len()));
    let bytes = value.as_bytes();
    let mut index = 0;
    while index < bytes.len() {
        if bytes[index] == b'%' {
            let hi = *bytes.get(index + 1).ok_or(ArgError::AmbiguousEncoding)?;
            let lo = *bytes.get(index + 2).ok_or(ArgError::AmbiguousEncoding)?;
            let hi = hex_value(hi).ok_or(ArgError::AmbiguousEncoding)?;
            let lo = hex_value(lo).ok_or(ArgError::AmbiguousEncoding)?;
            decoded.push((hi << 4) | lo);
            index += 3;
        } else {
            decoded.push(bytes[index]);
            index += 1;
        }
    }
    let decoded_text = std::str::from_utf8(&decoded).map_err(|_| ArgError::AmbiguousEncoding)?;
    if decoded_text.chars().any(char::is_control)
        || decoded.windows(3).any(|window| {
            window[0] == b'%' && hex_value(window[1]).is_some() && hex_value(window[2]).is_some()
        })
    {
        return Err(ArgError::AmbiguousEncoding);
    }
    Ok(Zeroizing::new(decoded_text.to_owned()))
}

fn hex_value(byte: u8) -> Option<u8> {
    match byte {
        b'0'..=b'9' => Some(byte - b'0'),
        b'a'..=b'f' => Some(byte - b'a' + 10),
        b'A'..=b'F' => Some(byte - b'A' + 10),
        _ => None,
    }
}

fn map_validation_error(error: ExternalToolValidationError) -> ArgError {
    match error {
        ExternalToolValidationError::InvalidEndpoint => ArgError::InvalidEndpoint,
        ExternalToolValidationError::InvalidUsername => ArgError::InvalidUsername,
        ExternalToolValidationError::InvalidDisplayName => ArgError::InvalidDisplayName,
        ExternalToolValidationError::InvalidCredential => ArgError::InvalidCredential,
        _ => ArgError::InvalidRequest,
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use pipit_core::external_tools::MAX_REQUEST_TTL_MS;

    fn args(values: &[&str]) -> Vec<String> {
        values.iter().map(|value| (*value).to_owned()).collect()
    }

    fn parse(tool: ToolId, values: &[&str]) -> Result<ExternalToolRequest, ArgError> {
        parse_args_at(tool, &args(values), 1_000_000)
    }

    #[test]
    fn securecrt_accepts_ssh2_options_and_rejects_scripts_or_saved_sessions() {
        let request = parse(
            ToolId::Securecrt,
            &[
                "/T",
                "/N",
                "prod-gw",
                "/SSH2",
                "/L",
                "ops",
                "/P",
                "2222",
                "/PASSWORD",
                "SS:mock%20secret",
                "gw.example",
            ],
        )
        .unwrap();
        assert_eq!(request.protocol, ToolProtocol::Ssh);
        assert_eq!(request.display_name, "prod-gw");
        assert_eq!(request.hostname, "gw.example");
        assert_eq!(request.port, 2222);
        assert_eq!(request.username, "ops");
        assert_eq!(request.credential.unwrap().expose(), "SS:mock%20secret");

        let lower = parse(
            ToolId::Securecrt,
            &["/t", "/ssh2", "/l", "ops", "/p", "2200", "[2001:db8::7]"],
        )
        .unwrap();
        assert_eq!(lower.hostname, "2001:db8::7");
        assert_eq!(lower.port, 2200);
        assert_eq!(lower.username, "ops");
        assert!(lower.credential.is_none());

        for arguments in [
            vec!["/S", "saved-session"],
            vec!["/SCRIPT", "run.py", "gw.example"],
            vec!["/TELNET", "gw.example"],
            vec!["/LOG", "session.log", "gw.example"],
            vec!["/ACCEPTHOSTKEYS", "gw.example"],
            vec!["/SSH2", "gw.example:2222", "/P", "2200"],
            vec!["/SSH2", "ops@gw.example", "/L", "other"],
            vec!["/SSH2", "ssh://ops:one@gw.example", "/PASSWORD", "two"],
        ] {
            assert!(parse(ToolId::Securecrt, &arguments).is_err());
        }
    }

    #[test]
    fn declared_xshell_and_putty_forms_preserve_gateway_identity() {
        let xshell = parse(
            ToolId::Xshell,
            &["-newtab", "demo", "-url", "ssh://ops@gw.example:2222"],
        )
        .unwrap();
        let putty = parse(ToolId::Putty, &["-ssh", "ops@gw.example", "-P", "2222"]).unwrap();
        for request in [&xshell, &putty] {
            assert_eq!(request.protocol, ToolProtocol::Ssh);
            assert_eq!(request.hostname, "gw.example");
            assert_eq!(request.port, 2222);
            assert_eq!(request.username, "ops");
            assert!(request.credential.is_none());
            assert_eq!(
                request.expires_at_ms - request.created_at_ms,
                MAX_REQUEST_TTL_MS
            );
        }
        assert_eq!(xshell.display_name, "demo");
    }

    #[test]
    fn putty_accepts_options_in_any_order_and_keeps_password_opaque() {
        let request = parse(
            ToolId::Putty,
            &[
                "-P",
                "2200",
                "-pw",
                "mock%20: @value",
                "-l",
                "ops",
                "-ssh",
                "gateway.example",
            ],
        )
        .unwrap();
        assert_eq!(request.hostname, "gateway.example");
        assert_eq!(request.port, 2200);
        assert_eq!(request.username, "ops");
        assert_eq!(
            request.credential.as_ref().unwrap().expose(),
            "mock%20: @value"
        );
        assert!(!format!("{request:?}").contains("mock%20: @value"));
    }

    #[test]
    fn five_launchers_preserve_ipv6_nonstandard_ports_and_one_use_values() {
        let examples = [
            (
                ToolId::Xshell,
                vec!["-url", "ssh://ops:mock%40ticket@[2001:db8::7]:2222/"],
            ),
            (
                ToolId::Putty,
                vec![
                    "-ssh",
                    "ops@[2001:db8::7]",
                    "-P",
                    "2222",
                    "-pw",
                    "mock@ticket",
                ],
            ),
            (
                ToolId::Winscp,
                vec!["sftp://ops:mock%40ticket@[2001:db8::7]:2222/"],
            ),
            (
                ToolId::Filezilla,
                vec!["sftp://ops:mock%40ticket@[2001:db8::7]:2222/"],
            ),
            (
                ToolId::Xftp,
                vec!["-newwin", "sftp://ops:mock%40ticket@[2001:db8::7]:2222/"],
            ),
        ];
        for (tool, arguments) in examples {
            let request = parse(tool, &arguments).unwrap();
            assert_eq!(request.tool_id, tool);
            assert_eq!(request.protocol, tool.protocol());
            assert_eq!(request.hostname, "2001:db8::7");
            assert_eq!(request.port, 2222);
            assert_eq!(request.username, "ops");
            assert_eq!(request.credential.unwrap().expose(), "mock@ticket");
        }
    }

    #[test]
    fn bastion_sftp_urls_allow_at_in_username_and_bracketed_ipv4() {
        for tool in [ToolId::Filezilla, ToolId::Winscp, ToolId::Xftp] {
            let request = parse(
                tool,
                &["sftp://dev@192.0.2.10_by_ops:SS:mocktoken@[198.51.100.5]:18000"],
            )
            .unwrap();
            assert_eq!(request.protocol, ToolProtocol::Sftp);
            assert_eq!(request.hostname, "198.51.100.5");
            assert_eq!(request.port, 18000);
            assert_eq!(request.username, "dev@192.0.2.10_by_ops");
            assert_eq!(request.credential.unwrap().expose(), "SS:mocktoken");
        }
        // Raw `@` inside the password field remains rejected as ambiguous.
        assert_eq!(
            parse(ToolId::Filezilla, &["sftp://dev:mock@else@[198.51.100.5]:22"]),
            Err(ArgError::InvalidEndpoint)
        );
        // Non-IP content inside brackets remains rejected.
        assert_eq!(
            parse(ToolId::Filezilla, &["sftp://dev:mock@[not-an-ip]:22"]),
            Err(ArgError::InvalidEndpoint)
        );
        // Bracketed IPv4 without explicit port defaults to 22.
        let request = parse(ToolId::Winscp, &["sftp://dev@192.0.2.10@[198.51.100.5]"]).unwrap();
        assert_eq!(request.hostname, "198.51.100.5");
        assert_eq!(request.port, 22);
        assert_eq!(request.username, "dev@192.0.2.10");
        assert!(request.credential.is_none());
    }

    #[test]
    fn file_launchers_only_request_sftp_at_the_original_gateway() {
        for tool in [ToolId::Winscp, ToolId::Filezilla, ToolId::Xftp] {
            let request = parse(tool, &["sftp://ops@gw.example:2222/"]).unwrap();
            assert_eq!(request.protocol, ToolProtocol::Sftp);
            assert_eq!(request.hostname, "gw.example");
            assert_eq!(request.username, "ops");
            assert_eq!(request.port, 2222);
            assert!(request.credential.is_none());
            for url in [
                "ftp://ops@gw.example/",
                "scp://ops@gw.example/",
                "ssh://ops@gw.example/",
            ] {
                assert_eq!(parse(tool, &[url]), Err(ArgError::UnsupportedProtocol));
            }
        }
    }

    #[test]
    fn default_port_and_missing_user_leave_authentication_to_the_confirmed_session() {
        for (tool, input) in [
            (ToolId::Xshell, "ssh://gw.example"),
            (ToolId::Putty, "gw.example"),
            (ToolId::Winscp, "sftp://gw.example/"),
        ] {
            let request = parse(tool, &[input]).unwrap();
            assert_eq!(request.port, 22);
            assert!(request.username.is_empty());
            assert!(request.credential.is_none());
        }
    }

    #[test]
    fn conflicting_or_repeated_identity_fields_are_rejected() {
        for arguments in [
            vec!["ops@gw.example:2222", "-P", "2200"],
            vec!["ops@gw.example", "-l", "other"],
            vec!["gw.example", "-P", "22", "-P", "22"],
            vec!["gw.example", "-l", "ops", "-l", "ops"],
            vec!["gw.example", "-pw", "mock-one", "-pw", "mock-two"],
            vec!["ssh://ops:mock-one@gw.example", "-pw", "mock-two"],
        ] {
            assert!(matches!(
                parse(ToolId::Putty, &arguments),
                Err(ArgError::ConflictingArgument | ArgError::DuplicateArgument)
            ));
        }
        assert!(
            parse(
                ToolId::Putty,
                &["ops@gw.example:2222", "-P", "2222", "-l", "ops"]
            )
            .is_ok()
        );
        assert_eq!(
            parse(
                ToolId::Xshell,
                &["-url", "ssh://gw.example", "-url", "ssh://other.example"]
            ),
            Err(ArgError::DuplicateArgument)
        );
    }

    #[test]
    fn commands_scripts_saved_sites_host_key_bypasses_and_auto_transfers_are_rejected() {
        for arguments in [
            vec!["-ssh", "gw.example", "-m", "run.cmd"],
            vec!["-load", "saved-site"],
            vec!["-ssh", "gw.example", "-hostkey", "*"],
            vec!["-ssh", "gw.example", "-proxycmd", "command"],
            vec!["-telnet", "gw.example"],
            vec!["-ssh", "gw.example", "echo secret"],
        ] {
            assert_eq!(
                parse(ToolId::Putty, &arguments),
                Err(ArgError::UnsupportedArgument)
            );
        }
        for arguments in [
            vec!["sftp://ops@gw.example/", "/script=transfer.txt"],
            vec!["sftp://ops@gw.example/", "/command", "get /file"],
            vec!["saved-site"],
            vec!["sftp://ops@gw.example/", "/hostkey=*"],
        ] {
            assert!(parse(ToolId::Winscp, &arguments).is_err());
        }
        assert_eq!(
            parse(ToolId::Filezilla, &["--site", "saved-site"]),
            Err(ArgError::UnsupportedArgument)
        );
        assert_eq!(
            parse(
                ToolId::Filezilla,
                &["sftp://ops@gw.example/", "--local", "C:\\download"]
            ),
            Err(ArgError::UnsupportedArgument)
        );
        assert_eq!(
            parse(ToolId::Xftp, &["-newwin", "saved-site"]),
            Err(ArgError::UnsupportedProtocol)
        );
        assert_eq!(
            parse(
                ToolId::Xshell,
                &[
                    "-newtab",
                    "demo",
                    "-url",
                    "ssh://ops@gw.example",
                    "-command",
                    "echo secret"
                ]
            ),
            Err(ArgError::UnsupportedArgument)
        );
    }

    #[test]
    fn url_fields_are_decoded_once_without_reinterpreting_delimiters() {
        let request = parse(
            ToolId::Winscp,
            &["sftp://ops%40realm:mock%3A%40%2F%3F%23%25@gw.example/"],
        )
        .unwrap();
        assert_eq!(request.username, "ops@realm");
        assert_eq!(request.credential.unwrap().expose(), "mock:@/?#%");
        let request = parse(
            ToolId::Filezilla,
            &["sftp://%E7%94%A8%E6%88%B7:mock+ticket@gw.example/"],
        )
        .unwrap();
        assert_eq!(request.username, "用户");
        assert_eq!(request.credential.unwrap().expose(), "mock+ticket");
        for url in [
            "sftp://ops%2540realm:mock@gw.example/",
            "sftp://ops:mock%252Fticket@gw.example/",
            "sftp://ops:mock%0a@gw.example/",
            "sftp://ops:mock%00@gw.example/",
            "sftp://ops:mock%FF@gw.example/",
            "sftp://ops:mock%@gw.example/",
            "sftp://ops:mock%GG@gw.example/",
        ] {
            assert_eq!(
                parse(ToolId::Winscp, &[url]),
                Err(ArgError::AmbiguousEncoding)
            );
        }
    }

    #[test]
    fn url_paths_options_and_ambiguous_authorities_are_rejected_without_fallback() {
        for url in [
            "sftp://ops:mock@gw.example/file.txt",
            "sftp://ops:mock@gw.example/?command=get",
            "sftp://ops:mock@gw.example/#site",
        ] {
            assert_eq!(
                parse(ToolId::Winscp, &[url]),
                Err(ArgError::UnsupportedLocation)
            );
        }
        for url in [
            "sftp://ops:mock@else@gw.example/",
            "sftp://ops:mock@gw.example%2eother/",
            "sftp://ops:mock@2001:db8::7/",
            "sftp://ops:mock@[fe80::1%25eth0]/",
            "sftp://ops:mock@gw.example:0/",
            "sftp://ops:mock@gw.example:65536/",
            "sftp://ops:mock@gw.example:22\\other/",
        ] {
            assert_eq!(
                parse(ToolId::Winscp, &[url]),
                Err(ArgError::InvalidEndpoint)
            );
        }
    }

    #[test]
    fn missing_empty_and_oversized_inputs_have_fixed_redacted_errors() {
        assert_eq!(parse(ToolId::Putty, &[]), Err(ArgError::EmptyInput));
        assert_eq!(
            parse(ToolId::Putty, &["gw.example", "-pw"]),
            Err(ArgError::MissingValue)
        );
        assert_eq!(
            parse(ToolId::Xshell, &["-url"]),
            Err(ArgError::MissingValue)
        );
        assert_eq!(
            parse(ToolId::Xftp, &["-newwin"]),
            Err(ArgError::MissingValue)
        );
        assert_eq!(
            parse(ToolId::Putty, &["gw.example", "-pw", ""]),
            Err(ArgError::InvalidCredential)
        );
        let huge = vec!["x".repeat(MAX_ARGUMENT_BYTES + 1)];
        assert_eq!(
            parse_args_at(ToolId::Putty, &huge, 1_000_000),
            Err(ArgError::ArgumentTooLarge)
        );
        let error = parse(
            ToolId::Putty,
            &["gw.example", "-unsupported=mock-sensitive-value"],
        )
        .unwrap_err();
        assert!(!error.to_string().contains("mock-sensitive-value"));
        assert!(!format!("{error:?}").contains("mock-sensitive-value"));
    }

    #[test]
    fn separate_real_clicks_have_separate_request_ids_and_no_shared_credentials() {
        let first = parse(
            ToolId::Putty,
            &["-ssh", "ops@gw.example", "-pw", "mock-first"],
        )
        .unwrap();
        let second = parse(
            ToolId::Putty,
            &["-ssh", "ops@gw.example", "-pw", "mock-second"],
        )
        .unwrap();
        assert_ne!(first.request_id, second.request_id);
        let mut first = first;
        first.clear_credential();
        assert!(first.credential.is_none());
        assert_eq!(second.credential.unwrap().expose(), "mock-second");
    }

    #[test]
    fn ordinary_external_links_continue_to_reject_url_passwords() {
        let tool = parse(
            ToolId::Xshell,
            &["-url", "ssh://ops:mock-password@gw.example:2222"],
        )
        .unwrap();
        assert_eq!(tool.credential.unwrap().expose(), "mock-password");
        assert!(
            pipit_core::parse_external_connection("ssh://ops:mock-password@gw.example:2222", "ops")
                .is_none()
        );
    }
}
