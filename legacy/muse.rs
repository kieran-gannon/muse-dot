use crate::{Error, Result, http};
use serde_json::json;
use std::{net::Ipv4Addr, path::Path, time::Duration};

pub fn question(text: &str) -> Option<&str> {
    let text = text.trim();
    let prefix = text.get(..8)?;
    if !prefix.eq_ignore_ascii_case("ask muse") {
        return None;
    }
    let rest = &text[8..];
    let separator = |c: char| c.is_whitespace() || ",:.-?!".contains(c);
    rest.starts_with(separator)
        .then(|| rest.trim_start_matches(separator))
}

pub async fn ask(state: &Path, text: &str) -> Result<String> {
    if text.is_empty() {
        return Ok("Say ask Muse followed by your question.".into());
    }
    use std::os::unix::fs::PermissionsExt;
    if tokio::fs::metadata(state.join("muse.conf"))
        .await?
        .permissions()
        .mode()
        & 0o077
        != 0
    {
        return Err(Error("muse_permissions"));
    }
    let config = tokio::fs::read_to_string(state.join("muse.conf")).await?;
    let (addr, key) = config.trim().split_once('\n').ok_or(Error("muse_config"))?;
    let addr: Ipv4Addr = addr.parse().map_err(|_| Error("muse_address"))?;
    if addr != Ipv4Addr::LOCALHOST && !(0x64400000..=0x647fffff).contains(&u32::from(addr))
        || key.len() != 64
        || !key.bytes().all(|b| b.is_ascii_hexdigit())
    {
        return Err(Error("muse_config"));
    }
    let client = reqwest::Client::builder()
        .no_proxy()
        .redirect(reqwest::redirect::Policy::none())
        .timeout(Duration::from_secs(40))
        .build()
        .map_err(|_| Error("muse_client"))?;
    let response = http::json(
        client
            .post(format!("http://{addr}:8791/ask"))
            .bearer_auth(key)
            .json(&json!({"text":text})),
    )
    .await?;
    let reply = response["reply"].as_str().unwrap_or("").trim();
    if reply.is_empty() || reply.len() > 2400 {
        return Err(Error("muse_reply"));
    }
    Ok(reply.to_owned())
}

#[test]
fn explicit_prefix_only() {
    assert_eq!(question("Ask Muse, why?"), Some("why?"));
    assert_eq!(question("ASK MUSE what time"), Some("what time"));
    assert_eq!(question("ask museum"), None);
    assert_eq!(question("set an alarm"), None);
    assert_eq!(question("🎵🎵🎵"), None);
}
