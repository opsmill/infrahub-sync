//! Behaviour checks of the `netbox` crate 0.13.0 against the mock server.
//! Usage: checks <base-url>

use netbox::models::Device;
use netbox::{Client, ClientConfig, Error, HttpHooks, Page, QueryBuilder, Resource};
use serde_json::{Value, json};
use std::collections::BTreeSet;
use std::time::{Duration, Instant};

fn describe(err: &Error) -> String {
    let variant = match err {
        Error::Http(inner) => format!(
            "Error::Http(timeout={}, connect={}, decode={}, status={:?})",
            inner.is_timeout(),
            inner.is_connect(),
            inner.is_decode(),
            inner.status()
        ),
        Error::ApiError { status, message, .. } => format!("Error::ApiError(status={status}, message={message:?})"),
        Error::Json(_) => "Error::Json".to_string(),
        Error::InvalidUrl(_) => "Error::InvalidUrl".to_string(),
        Error::Query(_) => "Error::Query".to_string(),
        Error::Config(_) => "Error::Config".to_string(),
        Error::Auth(_) => "Error::Auth".to_string(),
        Error::NotFound(_) => "Error::NotFound".to_string(),
        Error::Pagination(_) => "Error::Pagination".to_string(),
    };
    let mut text = format!("{variant} is_auth_error={} is_not_found={} display={:?}", err.is_auth_error(), err.is_not_found(), err.to_string());
    let mut source = std::error::Error::source(err);
    while let Some(inner) = source {
        text.push_str(&format!(" <- {inner}"));
        source = inner.source();
    }
    text
}

fn decode_page(label: &str, records: Value) {
    let body = json!({"count": 2, "next": null, "previous": null, "results": records}).to_string();
    match serde_json::from_str::<Page<Device>>(&body) {
        Ok(page) => println!("  decode {label}: OK, {} records", page.results.len()),
        Err(err) => println!("  decode {label}: FAILS for the whole page: {err}"),
    }
}

fn keys(prefix: &str, value: &Value, out: &mut BTreeSet<String>) {
    if let Value::Object(map) = value {
        for (key, inner) in map {
            let path = if prefix.is_empty() { key.clone() } else { format!("{prefix}.{key}") };
            out.insert(path.clone());
            keys(&path, inner, out);
        }
    }
}

struct BearerHook;
impl HttpHooks for BearerHook {
    fn on_request(&self, _method: &reqwest::Method, _path: &str, request: &mut reqwest::Request) -> netbox::Result<()> {
        request.headers_mut().insert(reqwest::header::AUTHORIZATION, "Bearer nbt_example.example".parse().expect("header"));
        Ok(())
    }
}

async fn hits(http: &reqwest::Client, base: &str, case: &str) -> u64 {
    let all: Value = http.get(format!("{base}/api/plugins/test/hits/")).send().await.expect("hits").json().await.expect("hits json");
    all.get(case).and_then(Value::as_u64).unwrap_or(0)
}

#[tokio::main]
async fn main() -> Result<(), Box<dyn std::error::Error>> {
    let base = std::env::args().nth(1).unwrap_or_else(|| "http://127.0.0.1:18080".to_string());
    let http = reqwest::Client::new();
    http.get(format!("{base}/api/plugins/test/reset/")).send().await?;
    let token = "0123456789abcdef0123456789abcdef01234567";
    let client = Client::new(ClientConfig::new(&base, token))?;

    println!("1. typed decode of Page<Device> (offline, records taken from the mock)");
    let sample = client.resource("dcim/devices/").list(Some(QueryBuilder::new().limit(2))).await?;
    let good = sample.results[0].clone();
    decode_page("unchanged records", json!([good.clone(), sample.results[1].clone()]));
    let mut extra = good.clone();
    extra["new_field_of_a_later_netbox"] = json!({"a": 1});
    extra["site"]["new_nested_field"] = json!("x");
    decode_page("unknown top-level and nested fields", json!([extra.clone()]));
    let back = serde_json::to_value(serde_json::from_value::<Device>(extra.clone())?)?;
    println!("    after typed -> Value: new_field_of_a_later_netbox kept={}, site.new_nested_field kept={}", back.get("new_field_of_a_later_netbox").is_some(), back["site"].get("new_nested_field").is_some());
    let mut missing = good.clone();
    missing.as_object_mut().expect("object").remove("site");
    decode_page("second record without `site` (required)", json!([good.clone(), missing]));
    let mut null_required = good.clone();
    null_required["site"] = Value::Null;
    decode_page("`site: null` (required, not optional)", json!([good.clone(), null_required]));
    let mut null_role = good.clone();
    null_role["role"] = Value::Null;
    decode_page("`role: null` (NetBox 3.x answered `device_role`)", json!([null_role]));
    let mut bad_enum = good.clone();
    bad_enum["face"] = json!({"value": "side", "label": "Side"});
    decode_page("`face.value: \"side\"` (not in the compiled enum)", json!([bad_enum]));
    let mut brief = json!({"id": 1, "url": "u", "display": "d", "name": "n", "description": ""});
    decode_page("a `?brief=1` record (id, url, display, name, description)", json!([brief.take()]));
    let mut wrong_type = good.clone();
    wrong_type["position"] = json!("12");
    decode_page("`position: \"12\"` (text where a number is compiled)", json!([wrong_type]));
    let mut nulls = good.clone();
    nulls["serial"] = Value::Null;
    nulls["description"] = Value::Null;
    nulls["tags"] = Value::Null;
    nulls["custom_fields"] = Value::Null;
    decode_page("null in `serial`, `description`, `tags`, `custom_fields`", json!([nulls]));

    println!("2. field fidelity of typed -> Value for an unchanged record");
    let round = serde_json::to_value(serde_json::from_value::<Device>(good.clone())?)?;
    let (mut before, mut after) = (BTreeSet::new(), BTreeSet::new());
    keys("", &good, &mut before);
    keys("", &round, &mut after);
    let lost: Vec<_> = before.difference(&after).cloned().collect();
    let changed: Vec<_> = before.intersection(&after).filter(|k| !k.contains('.') && good[k.as_str()] != round[k.as_str()]).cloned().collect();
    println!("    key paths before={} after={} lost={:?}", before.len(), after.len(), lost);
    println!("    top-level values that differ: {changed:?}");

    println!("3. typed decode failure through HTTP");
    let typed: Resource<Device> = Resource::dynamic(client.clone(), "plugins/test/bad-device/");
    match typed.list(None).await {
        Ok(page) => println!("    unexpected success: {} records", page.results.len()),
        Err(err) => println!("    typed list: {}", describe(&err)),
    }
    let generic = client.resource("plugins/test/bad-device/").list(None).await?;
    println!("    the same page through Resource<Value>: OK, {} records", generic.results.len());
    match client.resource("plugins/test/not-json/").list(None).await {
        Ok(_) => println!("    unexpected success"),
        Err(err) => println!("    HTML body with status 200, Resource<Value>::list: {}", describe(&err)),
    }
    match client.request_raw(reqwest::Method::GET, "plugins/test/not-json/", None).await {
        Ok(_) => println!("    unexpected success"),
        Err(err) => println!("    HTML body with status 200, request_raw: {}", describe(&err)),
    }

    println!("4. HTTP status errors (default configuration: 3 retries)");
    for case in ["401", "403", "404", "500", "429"] {
        let started = Instant::now();
        let result = client.resource(format!("plugins/test/{case}/")).list(None).await;
        let elapsed = started.elapsed();
        let requests = hits(&http, &base, case).await;
        match result {
            Ok(_) => println!("    {case}: unexpected success"),
            Err(err) => println!("    {case}: requests={requests} elapsed={:.2}s {}", elapsed.as_secs_f64(), describe(&err)),
        }
    }
    let started = Instant::now();
    let result = client.resource("plugins/test/429-twice/").list(None).await;
    println!(
        "    429 twice then 200 (the server sends Retry-After: 5): ok={} requests={} elapsed={:.2}s",
        result.is_ok(),
        hits(&http, &base, "429-twice").await,
        started.elapsed().as_secs_f64()
    );

    println!("5. timeout (server answers after 3 s, client timeout 1 s, 1 retry)");
    let short = Client::new(ClientConfig::new(&base, token).with_timeout(Duration::from_secs(1)).with_max_retries(1))?;
    let started = Instant::now();
    match short.resource("plugins/test/slow/").list(None).await {
        Ok(_) => println!("    unexpected success"),
        Err(err) => println!("    requests={} elapsed={:.2}s {}", hits(&http, &base, "slow").await, started.elapsed().as_secs_f64(), describe(&err)),
    }
    let refused = Client::new(ClientConfig::new("http://127.0.0.1:9", token).with_max_retries(0))?;
    match refused.resource("dcim/devices/").list(None).await {
        Ok(_) => println!("    unexpected success"),
        Err(err) => println!("    connection refused: {}", describe(&err)),
    }

    println!("6. request headers");
    let show = |page: Page<Value>| {
        let h = &page.results[0];
        format!("authorization={:?} user-agent={:?} accept={:?} accept-encoding={:?} content-type={:?}", h.get("authorization"), h.get("user-agent"), h.get("accept"), h.get("accept-encoding"), h.get("content-type"))
    };
    println!("    default client: {}", show(client.resource("plugins/test/echo-headers/").list(None).await?));
    let prebuilt = Client::new(ClientConfig::new(&base, token).with_http_client(reqwest::Client::builder().build()?))?;
    println!("    with_http_client(prebuilt): {}", show(prebuilt.resource("plugins/test/echo-headers/").list(None).await?));
    let hooked = Client::new(ClientConfig::new(&base, token).with_http_hooks(BearerHook))?;
    println!("    with_http_hooks(BearerHook): {}", show(hooked.resource("plugins/test/echo-headers/").list(None).await?));

    println!("7. query parameters chosen at run time");
    let query = QueryBuilder::new()
        .filter("last_updated__gte", "2026-11-01T00:00:00Z")
        .filter("cf_monitored", "true")
        .filter("tag", "env-1")
        .filter("tag", "env-2")
        .param("exclude", "config_context")
        .param("brief", "1")
        .limit(5);
    println!("    encoded: {}", serde_urlencoded::to_string(&query)?);
    Ok(())
}
