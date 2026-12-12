//! Checks that a custom CA, a proxy and connect/read timeouts can be set on the `netbox` client
//! through `with_http_client_builder`. Usage: tls_proxy_check <base-url> <ca.pem>

use netbox::{Client, ClientConfig};
use std::time::Duration;

#[tokio::main]
async fn main() -> Result<(), Box<dyn std::error::Error>> {
    let base = std::env::args().nth(1).ok_or("base url")?;
    let pem = std::fs::read(std::env::args().nth(2).ok_or("ca path")?)?;
    let token = "0123456789abcdef0123456789abcdef01234567";

    let ca = reqwest::Certificate::from_pem(&pem)?;
    let with_ca = Client::new(ClientConfig::new(&base, token).with_http_client_builder(move |builder| {
        builder
            .add_root_certificate(ca.clone())
            .connect_timeout(Duration::from_secs(5))
            .read_timeout(Duration::from_secs(60))
    }))?;
    let page = with_ca.resource("plugins/test/echo-headers/").list(None).await?;
    println!("custom CA + connect/read timeouts: client built, request ok, authorization sent={}", page.results[0].get("authorization").is_some());

    let via_proxy = Client::new(
        ClientConfig::new(&base, token)
            .with_max_retries(0)
            .with_http_client_builder(|builder| builder.proxy(reqwest::Proxy::all("http://127.0.0.1:9").expect("proxy url"))),
    )?;
    match via_proxy.resource("plugins/test/echo-headers/").list(None).await {
        Ok(_) => println!("proxy: request did NOT go through the proxy"),
        Err(err) => println!("proxy 127.0.0.1:9 (closed port): request fails as expected: {err}"),
    }
    Ok(())
}
