use serde::Deserialize;
use std::collections::HashMap;
use std::time::Instant;

#[derive(Deserialize)] struct Val { value: Option<String> }
#[derive(Deserialize)] struct Peer { hfid: Vec<String> }
#[derive(Deserialize)] struct Rel { node: Option<Peer> }
#[derive(Deserialize)] struct Node { id: String, name: Val, description: Val, serial: Val, role: Val, status: Val, asset_tag: Val, platform: Val, comment: Val, site: Rel }
#[derive(Deserialize)] struct Edge { node: Node }
#[derive(Deserialize)] struct Kind { edges: Vec<Edge> }
#[derive(Deserialize)] struct Data { #[serde(rename = "TestbenchDevice")] kind: Kind }
#[derive(Deserialize)] struct Page { data: Data }
#[derive(PartialEq)] struct Rec { local_id: String, attrs: [Option<String>; 8] }

fn load(path: &str) -> HashMap<String, Rec> {
    let raw = std::fs::read(path).unwrap();
    let mut out = HashMap::with_capacity(100_000);
    for line in raw.split(|b| *b == b'\n') {
        let page: Page = serde_json::from_slice(line).unwrap();
        for e in page.data.kind.edges {
            let n = e.node;
            let site = n.site.node.and_then(|p| p.hfid.into_iter().next());
            let name = n.name.value.clone().unwrap();
            out.insert(name, Rec { local_id: n.id, attrs: [n.description.value, n.serial.value, n.role.value, n.status.value, n.asset_tag.value, n.platform.value, n.comment.value, site] });
        }
    }
    out
}
fn main() {
    for _ in 0..3 {
        let t0 = Instant::now();
        let a = load("../src.jsonl");
        let t1 = Instant::now();
        let b = load("../dst.jsonl");
        let t2 = Instant::now();
        let mut upd = 0; let mut cre = 0; let mut del = 0;
        for (k, v) in &a { match b.get(k) { Some(o) => if v.attrs != o.attrs { upd += 1 }, None => cre += 1 } }
        for k in b.keys() { if !a.contains_key(k) { del += 1 } }
        let t3 = Instant::now();
        println!("rust: decode+convert one side {:.3} s, other side {:.3} s, compare {:.4} s; updates {} creates {} deletes {}", (t1-t0).as_secs_f64(), (t2-t1).as_secs_f64(), (t3-t2).as_secs_f64(), upd, cre, del);
    }
}
