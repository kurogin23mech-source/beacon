 use serde_json::Value;

use crate::{load_auth_token, refresh_id_token, resolve_api_url};

fn full_url(path: &str) -> String {
    format!("{}{}", resolve_api_url(), path)
}

pub fn cloud_get_raw(path: &str) -> Result<String, String> {
    let token = load_auth_token().ok_or("Not authenticated. Run: beacon auth login")?;
    let url = full_url(path);
    match ureq::get(&url)
        .set("Authorization", &format!("Bearer {}", token))
        .call()
    {
        Ok(resp) => resp.into_string().map_err(|e| format!("Read error: {}", e)),
        Err(ureq::Error::Status(401, _)) => {
            let new_token =
                refresh_id_token().ok_or("Token expired and refresh failed. Run: beacon auth login")?;
            ureq::get(&url)
                .set("Authorization", &format!("Bearer {}", new_token))
                .call()
                .map_err(|e| format!("API error: {}", e))?
                .into_string()
                .map_err(|e| format!("Read error: {}", e))
        }
        Err(e) => Err(format!("API error: {}", e)),
    }
}

pub fn cloud_get_unauthed(path: &str) -> Result<String, String> {
    let url = full_url(path);
    match ureq::get(&url).call() {
        Ok(resp) => resp.into_string().map_err(|e| format!("Read error: {}", e)),
        Err(e) => Err(format!("API error: {}", e)),
    }
}

pub fn cloud_post_json(path: &str, body: &Value) -> Result<String, String> {
    let token = load_auth_token().ok_or("Not authenticated. Run: beacon auth login")?;
    let url = full_url(path);
    let body_str = body.to_string();
    match ureq::post(&url)
        .set("Authorization", &format!("Bearer {}", token))
        .set("Content-Type", "application/json")
        .send_string(&body_str)
    {
        Ok(resp) => resp.into_string().map_err(|e| format!("Read error: {}", e)),
        Err(ureq::Error::Status(401, _)) => {
            let new_token =
                refresh_id_token().ok_or("Token expired and refresh failed. Run: beacon auth login")?;
            ureq::post(&url)
                .set("Authorization", &format!("Bearer {}", new_token))
                .set("Content-Type", "application/json")
                .send_string(&body_str)
                .map_err(|e| format!("API error: {}", e))?
                .into_string()
                .map_err(|e| format!("Read error: {}", e))
        }
        Err(ureq::Error::Status(code, resp)) => {
            let body = resp.into_string().unwrap_or_default();
            Err(format!("HTTP {}: {}", code, body))
        }
        Err(e) => Err(format!("API error: {}", e)),
    }
}

pub fn cloud_patch_json(path: &str, body: &Value) -> Result<String, String> {
    let token = load_auth_token().ok_or("Not authenticated. Run: beacon auth login")?;
    let url = full_url(path);
    let body_str = body.to_string();
    let do_call = |tok: &str| {
        ureq::request("PATCH", &url)
            .set("Authorization", &format!("Bearer {}", tok))
            .set("Content-Type", "application/json")
            .send_string(&body_str)
    };
    match do_call(&token) {
        Ok(resp) => resp.into_string().map_err(|e| format!("Read error: {}", e)),
        Err(ureq::Error::Status(401, _)) => {
            let new_token =
                refresh_id_token().ok_or("Token expired and refresh failed. Run: beacon auth login")?;
            do_call(&new_token)
                .map_err(|e| format!("API error: {}", e))?
                .into_string()
                .map_err(|e| format!("Read error: {}", e))
        }
        Err(ureq::Error::Status(code, resp)) => {
            let body = resp.into_string().unwrap_or_default();
            Err(format!("HTTP {}: {}", code, body))
        }
        Err(e) => Err(format!("API error: {}", e)),
    }
}

pub fn cloud_delete(path: &str) -> Result<String, String> {
    let token = load_auth_token().ok_or("Not authenticated. Run: beacon auth login")?;
    let url = full_url(path);
    let do_call = |tok: &str| {
        ureq::request("DELETE", &url)
            .set("Authorization", &format!("Bearer {}", tok))
            .call()
    };
    match do_call(&token) {
        Ok(resp) => resp.into_string().map_err(|e| format!("Read error: {}", e)),
        Err(ureq::Error::Status(401, _)) => {
            let new_token =
                refresh_id_token().ok_or("Token expired and refresh failed. Run: beacon auth login")?;
            do_call(&new_token)
                .map_err(|e| format!("API error: {}", e))?
                .into_string()
                .map_err(|e| format!("Read error: {}", e))
        }
        Err(ureq::Error::Status(code, resp)) => {
            let body = resp.into_string().unwrap_or_default();
            Err(format!("HTTP {}: {}", code, body))
        }
        Err(e) => Err(format!("API error: {}", e)),
    }
}
