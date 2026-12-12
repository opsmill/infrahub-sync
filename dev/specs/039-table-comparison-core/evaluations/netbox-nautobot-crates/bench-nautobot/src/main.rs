//! Reads every record of `dcim/devices/` from the mock server with the `nautobot` crate.
//! Usage: bench-nautobot <base-url> <mode> [page-size] [depth]

use nautobot::{Client, ClientConfig, QueryBuilder};
use serde_json::Value;
use std::time::{Duration, Instant};

type AnyError = Box<dyn std::error::Error + Send + Sync>;

#[tokio::main]
async fn main() -> Result<(), AnyError> {
    let args: Vec<String> = std::env::args().collect();
    let base = args.get(1).map(String::as_str).unwrap_or("http://127.0.0.1:18081");
    let mode = args.get(2).map(String::as_str).unwrap_or("typed-pages");
    let page_size: usize = args.get(3).and_then(|v| v.parse().ok()).unwrap_or(1000);
    let depth = args.get(4).map(String::as_str).unwrap_or("1");

    let client = Client::new(
        ClientConfig::new(base, "0123456789abcdef0123456789abcdef01234567")
            .with_timeout(Duration::from_secs(120))
            .with_max_retries(0),
    )?;
    let query = || QueryBuilder::new().limit(page_size).offset(0).param("depth", depth);
    let started = Instant::now();
    let (mut records, mut pages, mut name_bytes) = (0usize, 0usize, 0usize);

    match mode {
        "typed-pages" => {
            let mut paginator = client.dcim().devices().paginate(Some(query()))?;
            while let Some(page) = paginator.next_page().await? {
                pages += 1;
                records += page.results.len();
                for d in &page.results {
                    name_bytes += d.name.as_ref().and_then(|n| n.as_ref()).map_or(0, String::len);
                }
            }
        }
        "typed-collect" => {
            let all = client.dcim().devices().paginate(Some(query()))?.collect_all().await?;
            records = all.len();
            for d in &all {
                name_bytes += d.name.as_ref().and_then(|n| n.as_ref()).map_or(0, String::len);
            }
        }
        "dynamic-pages" => {
            let mut paginator = client.resource("dcim/devices/").paginate(Some(query()))?;
            while let Some(page) = paginator.next_page().await? {
                pages += 1;
                records += page.results.len();
                for d in &page.results {
                    name_bytes += d.get("name").and_then(Value::as_str).map_or(0, str::len);
                }
            }
        }
        "dynamic-collect" => {
            let all = client.resource("dcim/devices/").paginate(Some(query()))?.collect_all().await?;
            records = all.len();
            for d in &all {
                name_bytes += d.get("name").and_then(Value::as_str).map_or(0, str::len);
            }
        }
        // prints what the typed model keeps of one depth=1 record
        "fidelity" => {
            let generic = client.resource("dcim/devices/").list(Some(QueryBuilder::new().limit(1).param("depth", depth))).await?;
            let typed = client.dcim().devices().list(Some(QueryBuilder::new().limit(1).param("depth", depth))).await?;
            let original = &generic.results[0];
            let round = serde_json::to_value(&typed.results[0])?;
            for key in ["device_type", "status", "role", "location", "primary_ip4", "tags"] {
                println!("{key}:\n  server: {}\n  typed:  {}", original[key], round[key]);
            }
            let lost: Vec<&String> = original.as_object().map(|o| o.keys().filter(|k| round.get(k.as_str()).is_none()).collect()).unwrap_or_default();
            println!("top-level keys absent after typed -> Value: {lost:?}");
            return Ok(());
        }
        other => return Err(format!("unknown mode {other}").into()),
    }
    println!("mode={mode} depth={depth} records={records} pages={pages} name_bytes={name_bytes} elapsed_ms={}", started.elapsed().as_millis());
    Ok(())
}
