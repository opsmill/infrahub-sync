#![recursion_limit = "512"]
//! Mock NetBox / Nautobot list API for client-cost measurements.
//!
//! Serves `GET /api/dcim/devices/?limit=&offset=` with `count`, `next`, `previous`, `results`.
//! Pages are rendered once and cached as bytes, so a warmed server answers from memory.
//! Usage: mock-server <port> <netbox|nautobot> <total-records> [max-page-size]

use axum::{
    Router,
    extract::{Path, Query, State},
    http::{HeaderMap, StatusCode, header},
    response::{IntoResponse, Response},
    routing::get,
};
use bytes::Bytes;
use serde_json::{Value, json};
use std::collections::HashMap;
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{Arc, Mutex};

#[derive(Clone, Copy, PartialEq)]
enum Flavor {
    Netbox,
    Nautobot,
}

struct App {
    base: String,
    flavor: Flavor,
    total: usize,
    max_page: usize,
    cache: Mutex<HashMap<(usize, usize, bool), Bytes>>,
    hits: Mutex<HashMap<String, u64>>,
    requests: AtomicU64,
}

const SITES: usize = 200;
const ROLES: [&str; 8] = ["leaf", "spine", "border-leaf", "core-router", "access-switch", "firewall", "console-server", "pdu"];
const MODELS: [(&str, &str); 6] = [
    ("Arista", "DCS-7280SR3-48YC8"),
    ("Arista", "DCS-7050CX3-32S"),
    ("Juniper", "QFX5120-48Y"),
    ("Juniper", "MX480"),
    ("Cisco", "N9K-C93180YC-FX3"),
    ("Cisco", "C9300-48P"),
];
const PLATFORMS: [&str; 4] = ["eos", "junos", "nxos", "iosxe"];
const STATUSES: [(&str, &str); 4] = [("active", "Active"), ("planned", "Planned"), ("staged", "Staged"), ("offline", "Offline")];

fn slug(s: &str) -> String {
    s.to_lowercase().replace(' ', "-")
}

fn netbox_device(base: &str, i: usize) -> Value {
    let id = i + 1;
    let (mfr, model) = MODELS[i % MODELS.len()];
    let mfr_id = 1 + (i % MODELS.len()) / 2;
    let role = ROLES[i % ROLES.len()];
    let site_n = i % SITES;
    let site = format!("DC{:03}", site_n + 1);
    let platform = PLATFORMS[(i % MODELS.len()) * PLATFORMS.len() / MODELS.len()];
    let (st_v, st_l) = STATUSES[if i % 17 == 0 { 1 + i % 3 } else { 0 }];
    let name = format!("{}-{}-{:05}", site.to_lowercase(), role, id);
    let ip4 = format!("10.{}.{}.{}/32", (i >> 16) & 255, (i >> 8) & 255, i & 255);
    let api = format!("{base}/api");
    let brief = |kind: &str, id: usize, name: &str| {
        json!({
            "id": id,
            "url": format!("{api}/{kind}/{id}/"),
            "display": name,
            "name": name,
            "slug": slug(name),
            "description": ""
        })
    };
    let tenant = if i % 5 == 0 { Value::Null } else { brief("tenancy/tenants", 1 + i % 12, &format!("Tenant {}", 1 + i % 12)) };
    let rack_id = 1 + i % 4000;
    let primary4 = json!({
        "id": id,
        "url": format!("{api}/ipam/ip-addresses/{id}/"),
        "display": ip4,
        "family": {"value": 4, "label": "IPv4"},
        "address": ip4,
        "description": ""
    });
    json!({
        "id": id,
        "url": format!("{api}/dcim/devices/{id}/"),
        "display_url": format!("{base}/dcim/devices/{id}/"),
        "display": name,
        "name": name,
        "device_type": {
            "id": 1 + i % MODELS.len(),
            "url": format!("{api}/dcim/device-types/{}/", 1 + i % MODELS.len()),
            "display": model,
            "manufacturer": brief("dcim/manufacturers", mfr_id, mfr),
            "model": model,
            "slug": slug(model),
            "description": ""
        },
        "role": {
            "id": 1 + i % ROLES.len(),
            "url": format!("{api}/dcim/device-roles/{}/", 1 + i % ROLES.len()),
            "display": role,
            "name": role,
            "slug": role,
            "description": "",
            "_depth": 0
        },
        "tenant": tenant,
        "platform": brief("dcim/platforms", 1 + (i % MODELS.len()) * PLATFORMS.len() / MODELS.len(), platform),
        "serial": format!("SN{:010X}", (i as u64).wrapping_mul(2654435761) & 0xFF_FFFF_FFFF),
        "asset_tag": if i % 3 == 0 { Value::Null } else { json!(format!("AT-{id:07}")) },
        "site": brief("dcim/sites", site_n + 1, &site),
        "location": {
            "id": 1 + i % 800,
            "url": format!("{api}/dcim/locations/{}/", 1 + i % 800),
            "display": format!("{site} Hall {}", 1 + i % 4),
            "name": format!("{site} Hall {}", 1 + i % 4),
            "slug": format!("{}-hall-{}", site.to_lowercase(), 1 + i % 4),
            "description": "",
            "rack_count": 0,
            "_depth": 1
        },
        "rack": {
            "id": rack_id,
            "url": format!("{api}/dcim/racks/{rack_id}/"),
            "display": format!("R{rack_id:04}"),
            "name": format!("R{rack_id:04}"),
            "description": ""
        },
        "position": if i % 11 == 0 { Value::Null } else { json!(1.0 + (i % 42) as f64) },
        "face": if i % 11 == 0 { Value::Null } else { json!({"value": "front", "label": "Front"}) },
        "latitude": null,
        "longitude": null,
        "parent_device": null,
        "status": {"value": st_v, "label": st_l},
        "airflow": {"value": "front-to-rear", "label": "Front to rear"},
        "primary_ip": primary4,
        "primary_ip4": primary4,
        "primary_ip6": null,
        "oob_ip": null,
        "cluster": null,
        "virtual_chassis": null,
        "vc_position": null,
        "vc_priority": null,
        "description": format!("{role} in {site}, row {}", 1 + i % 20),
        "owner": null,
        "comments": "",
        "config_template": null,
        "config_context": {
            "ntp_servers": ["10.0.0.1", "10.0.0.2"],
            "dns": {"servers": ["10.0.1.1", "10.0.1.2"], "search": ["example.net"]},
            "syslog": [{"host": "10.0.2.1", "port": 514, "protocol": "udp"}],
            "snmp": {"location": site, "contact": "noc@example.net"},
            "bgp": {"asn": 65000 + site_n, "router_id": ip4.trim_end_matches("/32")}
        },
        "local_context_data": null,
        "tags": [
            {"id": 1 + i % 9, "url": format!("{api}/extras/tags/{}/", 1 + i % 9), "display_url": format!("{base}/extras/tags/{}/", 1 + i % 9), "display": format!("tag-{}", 1 + i % 9), "name": format!("tag-{}", 1 + i % 9), "slug": format!("tag-{}", 1 + i % 9), "color": "9e9e9e"},
            {"id": 10 + i % 3, "url": format!("{api}/extras/tags/{}/", 10 + i % 3), "display_url": format!("{base}/extras/tags/{}/", 10 + i % 3), "display": format!("env-{}", i % 3), "name": format!("env-{}", i % 3), "slug": format!("env-{}", i % 3), "color": "2196f3"}
        ],
        "custom_fields": {
            "purchase_date": "2024-03-01",
            "support_contract": format!("SC-{:06}", i % 5000),
            "monitored": i % 2 == 0,
            "rack_unit_power_w": 350 + (i % 9) * 50,
            "cmdb_id": format!("CI{:09}", id),
            "owner_team": null
        },
        "created": "2024-03-01T09:15:22.123456Z",
        "last_updated": "2026-11-20T14:02:11.654321Z",
        "console_port_count": 1,
        "console_server_port_count": 0,
        "power_port_count": 2,
        "power_outlet_count": 0,
        "interface_count": 56,
        "front_port_count": 0,
        "rear_port_count": 0,
        "device_bay_count": 0,
        "module_bay_count": 2,
        "inventory_item_count": 4
    })
}

/// A deterministic UUID-shaped string for object `kind` number `n`.
fn uuid(kind: u32, n: usize) -> String {
    format!("{kind:08x}-0000-4000-8000-{n:012x}")
}

fn nautobot_device(base: &str, i: usize, depth: usize) -> Value {
    let api = format!("{base}/api");
    let (mfr, model) = MODELS[i % MODELS.len()];
    let role = ROLES[i % ROLES.len()];
    let site_n = i % SITES;
    let site = format!("DC{:03}", site_n + 1);
    let (st_v, st_l) = STATUSES[if i % 17 == 0 { 1 + i % 3 } else { 0 }];
    let name = format!("{}-{}-{:05}", site.to_lowercase(), role, i + 1);
    let id = uuid(1, i);
    let rel = |kind: u32, n: usize, object_type: &str, path: &str, extra: Value| {
        let rid = uuid(kind, n);
        let mut v = json!({
            "id": rid,
            "object_type": object_type,
            "url": format!("{api}/{path}/{rid}/")
        });
        if depth > 0 {
            if let (Some(obj), Some(extra)) = (v.as_object_mut(), extra.as_object()) {
                for (k, val) in extra {
                    obj.insert(k.clone(), val.clone());
                }
            }
        }
        v
    };
    let ip4 = format!("10.{}.{}.{}/32", (i >> 16) & 255, (i >> 8) & 255, i & 255);
    json!({
        "id": id,
        "object_type": "dcim.device",
        "display": name,
        "url": format!("{api}/dcim/devices/{id}/"),
        "natural_slug": format!("{name}_{}", &id[..4]),
        "face": if i % 11 == 0 { Value::Null } else { json!({"value": "front", "label": "Front"}) },
        "local_config_context_data": null,
        "local_config_context_data_owner_object_id": null,
        "name": name,
        "serial": format!("SN{:010X}", (i as u64).wrapping_mul(2654435761) & 0xFF_FFFF_FFFF),
        "asset_tag": if i % 3 == 0 { Value::Null } else { json!(format!("AT-{:07}", i + 1)) },
        "position": if i % 11 == 0 { Value::Null } else { json!(1 + i % 42) },
        "device_redundancy_group_priority": null,
        "vc_position": null,
        "vc_priority": null,
        "comments": "",
        "local_config_context_schema": null,
        "local_config_context_data_owner_content_type": null,
        "device_type": rel(2, i % MODELS.len(), "dcim.devicetype", "dcim/device-types", json!({"display": format!("{mfr} {model}"), "model": model, "natural_slug": slug(model), "part_number": "", "u_height": 1, "is_full_depth": true, "comments": "", "manufacturer": {"id": uuid(3, (i % MODELS.len()) / 2), "object_type": "dcim.manufacturer", "url": format!("{api}/dcim/manufacturers/{}/", uuid(3, (i % MODELS.len()) / 2))}, "created": "2024-03-01T09:15:22.123456Z", "last_updated": "2026-11-20T14:02:11.654321Z"})),
        "status": rel(4, if i % 17 == 0 { 1 + i % 3 } else { 0 }, "extras.status", "extras/statuses", json!({"display": st_l, "name": st_l, "natural_slug": st_v, "color": "4caf50", "description": "", "content_types": ["dcim.device", "dcim.location"], "created": "2024-03-01T09:15:22.123456Z", "last_updated": "2026-11-20T14:02:11.654321Z"})),
        "role": rel(5, i % ROLES.len(), "extras.role", "extras/roles", json!({"display": role, "name": role, "natural_slug": role, "color": "9e9e9e", "weight": null, "description": "", "content_types": ["dcim.device"], "created": "2024-03-01T09:15:22.123456Z", "last_updated": "2026-11-20T14:02:11.654321Z"})),
        "tenant": if i % 5 == 0 { Value::Null } else { rel(6, i % 12, "tenancy.tenant", "tenancy/tenants", json!({"display": format!("Tenant {}", 1 + i % 12), "name": format!("Tenant {}", 1 + i % 12), "natural_slug": format!("tenant-{}", 1 + i % 12), "description": "", "comments": ""})) },
        "platform": rel(7, (i % MODELS.len()) * PLATFORMS.len() / MODELS.len(), "dcim.platform", "dcim/platforms", json!({"display": PLATFORMS[(i % MODELS.len()) * PLATFORMS.len() / MODELS.len()], "name": PLATFORMS[(i % MODELS.len()) * PLATFORMS.len() / MODELS.len()], "network_driver": "", "napalm_driver": "", "description": ""})),
        "location": rel(8, site_n, "dcim.location", "dcim/locations", json!({"display": site, "name": site, "natural_slug": site.to_lowercase(), "description": "", "facility": "", "asn": null, "time_zone": null, "physical_address": "", "latitude": null, "longitude": null})),
        "rack": rel(9, i % 4000, "dcim.rack", "dcim/racks", json!({"display": format!("R{:04}", 1 + i % 4000), "name": format!("R{:04}", 1 + i % 4000), "facility_id": null, "u_height": 42, "desc_units": false, "comments": ""})),
        "primary_ip4": rel(10, i, "ipam.ipaddress", "ipam/ip-addresses", json!({"display": ip4, "address": ip4, "host": ip4.trim_end_matches("/32"), "mask_length": 32, "ip_version": 4, "dns_name": "", "description": ""})),
        "primary_ip6": null,
        "cluster": null,
        "virtual_chassis": null,
        "device_redundancy_group": null,
        "software_version": null,
        "secrets_group": null,
        "controller_managed_device_group": null,
        "software_image_files": [],
        "created": "2024-03-01T09:15:22.123456Z",
        "last_updated": "2026-11-20T14:02:11.654321Z",
        "notes_url": format!("{api}/dcim/devices/{id}/notes/"),
        "custom_fields": {
            "purchase_date": "2024-03-01",
            "support_contract": format!("SC-{:06}", i % 5000),
            "monitored": i % 2 == 0,
            "rack_unit_power_w": 350 + (i % 9) * 50,
            "cmdb_id": format!("CI{:09}", i + 1),
            "owner_team": null
        },
        "tags": [
            rel(11, i % 9, "extras.tag", "extras/tags", json!({"display": format!("tag-{}", 1 + i % 9), "name": format!("tag-{}", 1 + i % 9), "color": "9e9e9e", "description": ""})),
            rel(11, 10 + i % 3, "extras.tag", "extras/tags", json!({"display": format!("env-{}", i % 3), "name": format!("env-{}", i % 3), "color": "2196f3", "description": ""}))
        ],
        "parent_bay": null
    })
}

fn render_page(app: &App, limit: usize, offset: usize, depth: usize, extra_query: &str) -> Bytes {
    let end = (offset + limit).min(app.total);
    let results: Vec<Value> = (offset.min(end)..end)
        .map(|i| match app.flavor {
            Flavor::Netbox => netbox_device(&app.base, i),
            Flavor::Nautobot => nautobot_device(&app.base, i, depth),
        })
        .collect();
    let link = |o: usize| format!("{}/api/dcim/devices/?limit={limit}&offset={o}{extra_query}", app.base);
    let next = if end < app.total { json!(link(end)) } else { Value::Null };
    let previous = if offset > 0 { json!(link(offset.saturating_sub(limit))) } else { Value::Null };
    let body = json!({"count": app.total, "next": next, "previous": previous, "results": results});
    Bytes::from(serde_json::to_vec(&body).expect("serialize page"))
}

fn json_response(status: StatusCode, body: Bytes) -> Response {
    (status, [(header::CONTENT_TYPE, "application/json")], body).into_response()
}

async fn devices(State(app): State<Arc<App>>, Query(q): Query<HashMap<String, String>>) -> Response {
    app.requests.fetch_add(1, Ordering::Relaxed);
    let mut limit: usize = q.get("limit").and_then(|v| v.parse().ok()).unwrap_or(50);
    if limit == 0 || limit > app.max_page {
        limit = app.max_page;
    }
    let offset: usize = q.get("offset").and_then(|v| v.parse().ok()).unwrap_or(0);
    let depth: usize = q.get("depth").and_then(|v| v.parse().ok()).unwrap_or(1);
    let depth_flag = app.flavor == Flavor::Nautobot && depth > 0;
    let extra_query = if app.flavor == Flavor::Nautobot { format!("&depth={depth}") } else { String::new() };
    let key = (limit, offset, depth_flag);
    if let Some(hit) = app.cache.lock().expect("cache").get(&key).cloned() {
        return json_response(StatusCode::OK, hit);
    }
    let app2 = app.clone();
    let body = tokio::task::spawn_blocking(move || render_page(&app2, limit, offset, depth, &extra_query))
        .await
        .expect("render");
    app.cache.lock().expect("cache").insert(key, body.clone());
    json_response(StatusCode::OK, body)
}

/// Behaviour endpoints used by the checks, not by the measurements.
async fn behaviour(State(app): State<Arc<App>>, Path(case): Path<String>, headers: HeaderMap) -> Response {
    let n = {
        let mut hits = app.hits.lock().expect("hits");
        let n = hits.entry(case.clone()).or_insert(0);
        *n += 1;
        *n
    };
    let page = |results: Value| Bytes::from(json!({"count": 1, "next": null, "previous": null, "results": results}).to_string());
    let detail = |s: &str| Bytes::from(json!({"detail": s}).to_string());
    match case.as_str() {
        "echo-headers" => {
            let h: HashMap<String, String> = headers.iter().map(|(k, v)| (k.to_string(), v.to_str().unwrap_or("").to_string())).collect();
            json_response(StatusCode::OK, page(json!([h])))
        }
        "bad-device" => {
            // two device records; the second has no `site`, as a `?fields=` or `?brief=1` answer would
            let good = netbox_device(&app.base, 0);
            let mut bad = netbox_device(&app.base, 1);
            if let Some(obj) = bad.as_object_mut() {
                obj.remove("site");
            }
            json_response(StatusCode::OK, page(json!([good, bad])))
        }
        "401" => json_response(StatusCode::UNAUTHORIZED, detail("Invalid token")),
        "403" => json_response(StatusCode::FORBIDDEN, detail("You do not have permission to perform this action.")),
        "404" => json_response(StatusCode::NOT_FOUND, detail("Not found.")),
        "429" => (StatusCode::TOO_MANY_REQUESTS, [(header::CONTENT_TYPE, "application/json"), (header::RETRY_AFTER, "5")], detail("Request was throttled.")).into_response(),
        "429-twice" if n <= 2 => (StatusCode::TOO_MANY_REQUESTS, [(header::CONTENT_TYPE, "application/json"), (header::RETRY_AFTER, "5")], detail("Request was throttled.")).into_response(),
        "429-twice" => json_response(StatusCode::OK, page(json!([{"id": 1}]))),
        "500" => json_response(StatusCode::INTERNAL_SERVER_ERROR, Bytes::from_static(b"<html>Server Error</html>")),
        "slow" => {
            tokio::time::sleep(std::time::Duration::from_secs(3)).await;
            json_response(StatusCode::OK, page(json!([{"id": 1}])))
        }
        "not-json" => json_response(StatusCode::OK, Bytes::from_static(b"<html>login page</html>")),
        "hits" => {
            let hits = app.hits.lock().expect("hits").clone();
            json_response(StatusCode::OK, Bytes::from(json!(hits).to_string()))
        }
        "reset" => {
            app.hits.lock().expect("hits").clear();
            json_response(StatusCode::OK, Bytes::from_static(b"{}"))
        }
        _ => json_response(StatusCode::NOT_FOUND, detail("Not found.")),
    }
}

async fn status(State(app): State<Arc<App>>) -> Response {
    let body = match app.flavor {
        Flavor::Netbox => json!({"django-version": "5.2.8", "installed-apps": {}, "netbox-version": "4.7.4", "netbox-full-version": "4.7.4", "plugins": {}, "python-version": "3.12.3", "rq-workers-running": 1}),
        Flavor::Nautobot => json!({"django-version": "4.2.24", "installed-apps": {}, "nautobot-version": "3.2.8", "nautobot-apps": {}, "plugins": {}, "python-version": "3.12.3", "celery-workers-running": 1}),
    };
    json_response(StatusCode::OK, Bytes::from(body.to_string()))
}

async fn stats(State(app): State<Arc<App>>) -> Response {
    let cached = app.cache.lock().expect("cache").len();
    let bytes: usize = app.cache.lock().expect("cache").values().map(Bytes::len).sum();
    json_response(StatusCode::OK, Bytes::from(json!({"requests": app.requests.load(Ordering::Relaxed), "cached_pages": cached, "cached_bytes": bytes}).to_string()))
}

#[tokio::main]
async fn main() {
    let args: Vec<String> = std::env::args().collect();
    let port: u16 = args.get(1).and_then(|v| v.parse().ok()).unwrap_or(18080);
    let flavor = match args.get(2).map(String::as_str) {
        Some("nautobot") => Flavor::Nautobot,
        _ => Flavor::Netbox,
    };
    let total: usize = args.get(3).and_then(|v| v.parse().ok()).unwrap_or(100_000);
    let max_page: usize = args.get(4).and_then(|v| v.parse().ok()).unwrap_or(1000);
    let app = Arc::new(App {
        base: format!("http://127.0.0.1:{port}"),
        flavor,
        total,
        max_page,
        cache: Mutex::new(HashMap::new()),
        hits: Mutex::new(HashMap::new()),
        requests: AtomicU64::new(0),
    });
    let router = Router::new()
        .route("/api/dcim/devices/", get(devices))
        .route("/api/status/", get(status))
        .route("/api/plugins/test/{case}/", get(behaviour))
        .route("/stats", get(stats))
        .with_state(app);
    let listener = tokio::net::TcpListener::bind(("127.0.0.1", port)).await.expect("bind");
    eprintln!("mock-server listening on 127.0.0.1:{port}");
    axum::serve(listener, router).await.expect("serve");
}
