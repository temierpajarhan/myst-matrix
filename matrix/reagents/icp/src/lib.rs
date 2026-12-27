//! ICP canister re-animator (rare emergency backup for the meta-actor).
//!
//! Design rules:
//! * the timer is rare: one tick every 4 hours by default. Free-tier cycles
//!   (~10T) must survive a long time without repeated subnet charges;
//! * the canister holds ONLY a narrow `REANIMATOR_TICK_TOKEN`. Never put the
//!   main `ACTOR_AUTH_TOKEN` or `STATE_KEY` here: canister state is visible to
//!   the subnet's replica operators in principle;
//! * every call carries an `Idempotency-Key` derived from the canister's own
//!   round/timestamp, so a replayed outcall is a no-op on the target;
//! * the `transform` function drops unstable headers so all replicas agree on
//!   one response body.
use candid::{CandidType, Deserialize};
use ic_cdk_management_canister::{
    HttpMethod, HttpRequest, HttpRequestResult, TransformContext, TransformFunc,
};
use std::cell::RefCell;
use std::time::Duration;

const DEFAULT_TICK_SECONDS: u64 = 4 * 60 * 60;
/// Small fixed cap: consensus on the body stays cheap and stable.
const MAX_RESPONSE_BYTES: u64 = 2_048;
/// Hard ceiling for one outcall. Under pricing v2 the builder attaches the
/// computed cost; this budget just refuses anything unexpectedly expensive.
const MAX_TICK_CYCLES: u128 = 2_000_000_000;
/// The transform only drops headers, so a tiny instruction estimate is honest.
const EXPECTED_TRANSFORM_INSTRUCTIONS: u64 = 2_000_000;

#[derive(Clone, Default, CandidType, Deserialize)]
struct Config {
    url: String,
    idempotency_key: String,
    ticks: u64,
}

thread_local! {
    static CONFIG: RefCell<Config> = RefCell::new(Config::default());
    static TICK_TOKEN: RefCell<String> = RefCell::new(String::new());
}

#[ic_cdk::init]
fn init(url: String) {
    CONFIG.with(|cfg| {
        let mut cfg = cfg.borrow_mut();
        cfg.url = url;
        cfg.idempotency_key = String::new();
    });
    schedule(DEFAULT_TICK_SECONDS);
}

#[ic_cdk::pre_upgrade]
fn pre_upgrade() {
    let cfg = CONFIG.with(|cfg| cfg.borrow().clone());
    let token = TICK_TOKEN.with(|token| token.borrow().clone());
    ic_cdk::storage::stable_save((cfg, token)).expect("stable save");
}

#[ic_cdk::post_upgrade]
fn post_upgrade() {
    if let Ok((cfg, token)) = ic_cdk::storage::stable_restore::<(Config, String)>() {
        CONFIG.with(|slot| *slot.borrow_mut() = cfg);
        TICK_TOKEN.with(|slot| *slot.borrow_mut() = token);
    }
    schedule(DEFAULT_TICK_SECONDS);
}

fn schedule(seconds: u64) {
    // ic-cdk-timers 1.0 takes an async closure; ic_cdk::spawn no longer exists.
    ic_cdk_timers::set_timer_interval(Duration::from_secs(seconds.max(60)), || async {
        let _ = tick_inner().await;
    });
}

/// Narrow tick token: this is NOT the meta-actor `ACTOR_AUTH_TOKEN`.
#[ic_cdk::update]
fn configure(url: String, tick_token: String) -> Result<String, String> {
    if tick_token.is_empty() {
        return Err("REANIMATOR_TICK_TOKEN must not be empty".to_string());
    }
    if tick_token == "ACTOR_AUTH_TOKEN" || tick_token == "STATE_KEY" {
        return Err("refusing a reserved secret name".to_string());
    }
    if url.is_empty() || !url.starts_with("https://") {
        return Err("reanimator URL must be https".to_string());
    }
    CONFIG.with(|cfg| {
        let mut cfg = cfg.borrow_mut();
        cfg.url = url;
        cfg.idempotency_key = String::new();
    });
    TICK_TOKEN.with(|token| *token.borrow_mut() = tick_token);
    Ok("configured".to_string())
}

#[ic_cdk::query]
fn get_config() -> Config {
    CONFIG.with(|cfg| cfg.borrow().clone())
}

#[ic_cdk::query]
fn ping() -> String {
    CONFIG.with(|cfg| {
        let cfg = cfg.borrow();
        format!("reanimator {} ticks", cfg.ticks)
    })
}

/// Deterministic key: `ic_cdk::api::time()` is consensus time, identical on
/// every replica. Never mix in randomness or a local performance counter.
fn next_idempotency_key() -> String {
    format!("icp-{}", ic_cdk::api::time())
}

#[ic_cdk::update]
fn tick() -> Result<String, String> {
    CONFIG.with(|cfg| {
        cfg.borrow_mut().ticks += 1;
    });
    // The background timer uses the async path; an explicit call only advances the counter.
    Ok("scheduled".to_string())
}

async fn tick_inner() -> Result<String, String> {
    let (url, key) = CONFIG.with(|cfg| {
        let mut cfg = cfg.borrow_mut();
        cfg.ticks += 1;
        // Fresh consensus-time key per tick: a replay of the previous tick is a no-op.
        cfg.idempotency_key = next_idempotency_key();
        (cfg.url.clone(), cfg.idempotency_key.clone())
    });
    if url.is_empty() {
        return Err("reanimator is not configured".to_string());
    }
    let token = TICK_TOKEN.with(|token| token.borrow().clone());
    if token.is_empty() {
        return Err("tick token is not set".to_string());
    }
    let request = HttpRequest::new(url)
        .with_method(HttpMethod::POST)
        .with_header("Content-Type", "application/json")
        .with_header("Authorization", format!("Bearer {token}"))
        .with_header("Idempotency-Key", key)
        .with_body(b"{}".to_vec())
        .with_max_response_bytes(MAX_RESPONSE_BYTES)
        .with_expected_transformed_response_bytes(MAX_RESPONSE_BYTES)
        .with_expected_transform_instructions(EXPECTED_TRANSFORM_INSTRUCTIONS)
        .with_transform(TransformContext {
            function: TransformFunc::new(ic_cdk::api::canister_self(), "transform".to_string()),
            context: Vec::new(),
        });
    let cost = request.get_cost();
    if cost > MAX_TICK_CYCLES {
        return Err(format!("outcall needs {cost} cycles, above the {MAX_TICK_CYCLES} budget"));
    }
    let response = request
        .send()
        .await
        .map_err(|err| format!("http_request failed: {err}"))?;
    let text = String::from_utf8_lossy(&response.body).trim().to_string();
    if text == "{\"ok\":true}" {
        Ok(text)
    } else {
        Err(format!("unexpected body: {}", &text[..text.len().min(200)]))
    }
}

/// Strip volatile headers so all replicas hash the same response.
/// Candid shape: `(record { response; context }) -> (record { response })`.
#[ic_cdk::query]
fn transform(response: HttpRequestResult, _context: Vec<u8>) -> HttpRequestResult {
    HttpRequestResult {
        status: response.status,
        headers: Vec::new(),
        body: response.body,
    }
}
