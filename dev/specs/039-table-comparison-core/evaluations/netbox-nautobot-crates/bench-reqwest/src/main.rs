//! Reads every record of `dcim/devices/` from the mock server with plain `reqwest`.
//! Usage: bench-reqwest <base-url> <mode> [page-size] [concurrency]

use futures::stream::{self, StreamExt, TryStreamExt};
use serde::Deserialize;
use serde::de::{DeserializeSeed, IgnoredAny, MapAccess, Visitor};
use serde_json::{Map, Value};
use std::collections::HashSet;
use std::fmt;
use std::time::{Duration, Instant};

type AnyError = Box<dyn std::error::Error + Send + Sync>;

#[derive(Deserialize)]
struct Page<T> {
    count: usize,
    next: Option<String>,
    results: Vec<T>,
}

fn touch(devices: &[Value], acc: &mut (u64, u64)) {
    for d in devices {
        acc.0 += d.get("id").and_then(Value::as_u64).unwrap_or(0);
        acc.1 += d.get("name").and_then(Value::as_str).map_or(0, str::len) as u64;
    }
}

/// Decodes one record and keeps only the top-level fields named at run time.
struct KeepFields<'a>(&'a HashSet<String>);

impl<'de> DeserializeSeed<'de> for KeepFields<'_> {
    type Value = Map<String, Value>;
    fn deserialize<D: serde::Deserializer<'de>>(self, deserializer: D) -> Result<Self::Value, D::Error> {
        deserializer.deserialize_map(self)
    }
}

impl<'de> Visitor<'de> for KeepFields<'_> {
    type Value = Map<String, Value>;
    fn expecting(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str("a record object")
    }
    fn visit_map<A: MapAccess<'de>>(self, mut map: A) -> Result<Self::Value, A::Error> {
        let mut kept = Map::new();
        while let Some(key) = map.next_key::<String>()? {
            if self.0.contains(&key) {
                kept.insert(key, map.next_value()?);
            } else {
                map.next_value::<IgnoredAny>()?;
            }
        }
        Ok(kept)
    }
}

struct RecordList<'a>(&'a HashSet<String>);

impl<'de> DeserializeSeed<'de> for RecordList<'_> {
    type Value = Vec<Map<String, Value>>;
    fn deserialize<D: serde::Deserializer<'de>>(self, deserializer: D) -> Result<Self::Value, D::Error> {
        deserializer.deserialize_seq(self)
    }
}

impl<'de> Visitor<'de> for RecordList<'_> {
    type Value = Vec<Map<String, Value>>;
    fn expecting(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str("a list of records")
    }
    fn visit_seq<A: serde::de::SeqAccess<'de>>(self, mut seq: A) -> Result<Self::Value, A::Error> {
        let mut out = Vec::with_capacity(seq.size_hint().unwrap_or(0));
        while let Some(record) = seq.next_element_seed(KeepFields(self.0))? {
            out.push(record);
        }
        Ok(out)
    }
}

struct FilteredPage<'a>(&'a HashSet<String>);

impl<'de> DeserializeSeed<'de> for FilteredPage<'_> {
    type Value = (Option<String>, Vec<Map<String, Value>>);
    fn deserialize<D: serde::Deserializer<'de>>(self, deserializer: D) -> Result<Self::Value, D::Error> {
        deserializer.deserialize_map(self)
    }
}

impl<'de> Visitor<'de> for FilteredPage<'_> {
    type Value = (Option<String>, Vec<Map<String, Value>>);
    fn expecting(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str("a page object")
    }
    fn visit_map<A: MapAccess<'de>>(self, mut map: A) -> Result<Self::Value, A::Error> {
        let mut next = None;
        let mut results = Vec::new();
        while let Some(key) = map.next_key::<String>()? {
            match key.as_str() {
                "next" => next = map.next_value()?,
                "results" => results = map.next_value_seed(RecordList(self.0))?,
                _ => {
                    map.next_value::<IgnoredAny>()?;
                }
            }
        }
        Ok((next, results))
    }
}

#[tokio::main]
async fn main() -> Result<(), AnyError> {
    let args: Vec<String> = std::env::args().collect();
    let base = args.get(1).map(String::as_str).unwrap_or("http://127.0.0.1:18080");
    let mode = args.get(2).map(String::as_str).unwrap_or("value-pages");
    let page_size: usize = args.get(3).and_then(|v| v.parse().ok()).unwrap_or(1000);
    let concurrency: usize = args.get(4).and_then(|v| v.parse().ok()).unwrap_or(4);

    let mut headers = reqwest::header::HeaderMap::new();
    headers.insert(
        reqwest::header::AUTHORIZATION,
        "Token 0123456789abcdef0123456789abcdef01234567".parse()?,
    );
    headers.insert(reqwest::header::ACCEPT, "application/json".parse()?);
    let http = reqwest::Client::builder()
        .default_headers(headers)
        .timeout(Duration::from_secs(120))
        .build()?;
    let first_url = format!("{base}/api/dcim/devices/?limit={page_size}&offset=0");
    let started = Instant::now();
    let mut acc = (0u64, 0u64);
    let mut records = 0usize;
    let mut pages = 0usize;

    match mode {
        // follow `next`, one page in memory at a time
        "value-pages" => {
            let mut url = Some(first_url);
            while let Some(u) = url {
                let page: Page<Value> = http.get(&u).send().await?.error_for_status()?.json().await?;
                pages += 1;
                records += page.results.len();
                touch(&page.results, &mut acc);
                url = page.next;
            }
        }
        // follow `next`, all records held in one Vec
        "value-collect" => {
            let mut all: Vec<Value> = Vec::new();
            let mut url = Some(first_url);
            while let Some(u) = url {
                let page: Page<Value> = http.get(&u).send().await?.error_for_status()?.json().await?;
                all.extend(page.results);
                url = page.next;
            }
            records = all.len();
            touch(&all, &mut acc);
        }
        // pages requested concurrently by offset
        "value-concurrent" => {
            let probe: Page<Value> = http
                .get(format!("{base}/api/dcim/devices/?limit=1&offset=0"))
                .send()
                .await?
                .error_for_status()?
                .json()
                .await?;
            let offsets: Vec<usize> = (0..probe.count).step_by(page_size).collect();
            let mut pages_stream = stream::iter(offsets)
                .map(|offset| {
                    let http = http.clone();
                    let url = format!("{base}/api/dcim/devices/?limit={page_size}&offset={offset}");
                    async move {
                        let page: Page<Value> = http.get(&url).send().await?.error_for_status()?.json().await?;
                        Ok::<_, reqwest::Error>(page)
                    }
                })
                .buffer_unordered(concurrency);
            while let Some(page) = pages_stream.try_next().await? {
                pages += 1;
                records += page.results.len();
                touch(&page.results, &mut acc);
            }
        }
        // one spawned task per page, decoded inside the task (as a library call that fetches and decodes would)
        "value-spawn-inline" => {
            let probe: Page<Value> = http
                .get(format!("{base}/api/dcim/devices/?limit=1&offset=0"))
                .send()
                .await?
                .error_for_status()?
                .json()
                .await?;
            let offsets: Vec<usize> = (0..probe.count).step_by(page_size).collect();
            let mut pages_stream = stream::iter(offsets)
                .map(|offset| {
                    let http = http.clone();
                    let url = format!("{base}/api/dcim/devices/?limit={page_size}&offset={offset}");
                    tokio::spawn(async move {
                        let page: Page<Value> = http.get(&url).send().await?.error_for_status()?.json().await?;
                        Ok::<_, reqwest::Error>(page)
                    })
                })
                .buffer_unordered(concurrency);
            while let Some(joined) = pages_stream.next().await {
                let page = joined??;
                pages += 1;
                records += page.results.len();
                touch(&page.results, &mut acc);
            }
        }
        // concurrent pages, each decoded on a blocking thread
        "value-concurrent-offload" => {
            let probe: Page<Value> = http
                .get(format!("{base}/api/dcim/devices/?limit=1&offset=0"))
                .send()
                .await?
                .error_for_status()?
                .json()
                .await?;
            let offsets: Vec<usize> = (0..probe.count).step_by(page_size).collect();
            let mut pages_stream = stream::iter(offsets)
                .map(|offset| {
                    let http = http.clone();
                    let url = format!("{base}/api/dcim/devices/?limit={page_size}&offset={offset}");
                    async move {
                        let body = http.get(&url).send().await?.error_for_status()?.bytes().await?;
                        let page = tokio::task::spawn_blocking(move || serde_json::from_slice::<Page<Value>>(&body)).await??;
                        Ok::<_, AnyError>(page)
                    }
                })
                .buffer_unordered(concurrency);
            while let Some(page) = pages_stream.try_next().await? {
                pages += 1;
                records += page.results.len();
                touch(&page.results, &mut acc);
            }
        }
        // follow `next`; keep only the fields named at run time, all records held
        "fields-collect" => {
            let keep: HashSet<String> = ["id", "name", "serial", "asset_tag", "device_type", "role", "site", "status", "primary_ip4", "tags", "custom_fields", "last_updated"]
                .iter()
                .map(|s| s.to_string())
                .collect();
            let mut all: Vec<Map<String, Value>> = Vec::new();
            let mut url = Some(first_url);
            while let Some(u) = url {
                let body = http.get(&u).send().await?.error_for_status()?.bytes().await?;
                let mut de = serde_json::Deserializer::from_slice(&body);
                let (next, results) = FilteredPage(&keep).deserialize(&mut de)?;
                pages += 1;
                all.extend(results);
                url = next;
            }
            records = all.len();
            for d in &all {
                acc.0 += d.get("id").and_then(Value::as_u64).unwrap_or(0);
                acc.1 += d.get("name").and_then(Value::as_str).map_or(0, str::len) as u64;
            }
        }
        other => return Err(format!("unknown mode {other}").into()),
    }

    println!(
        "mode={mode} records={records} pages={pages} id_sum={} name_bytes={} elapsed_ms={}",
        acc.0,
        acc.1,
        started.elapsed().as_millis()
    );
    Ok(())
}
