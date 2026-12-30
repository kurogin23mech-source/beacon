 use serde::Deserialize;
use tauri::State;

use crate::cloud_http::{cloud_delete, cloud_get_raw, cloud_patch_json, cloud_post_json};
use crate::AppState;

#[tauri::command]
pub fn cloud_list_members(
    state: State<AppState>,
    project_id: Option<String>,
) -> Result<String, String> {
    let pid = resolve_pid(&state, project_id)?;
    cloud_get_raw(&format!("/api/projects/{}/members", pid))
}

#[derive(Deserialize)]
pub struct InviteMemberArgs {
    pub email: String,
    pub role: String,
}

#[tauri::command]
pub fn cloud_invite_member(
    state: State<AppState>,
    project_id: Option<String>,
    args: InviteMemberArgs,
) -> Result<String, String> {
    let pid = resolve_pid(&state, project_id)?;
    let body = serde_json::json!({
        "email": args.email,
        "role": args.role,
    });
    cloud_post_json(&format!("/api/projects/{}/members", pid), &body)
}

#[derive(Deserialize)]
pub struct ChangeRoleArgs {
    pub email: String,
    pub role: String,
}

#[tauri::command]
pub fn cloud_change_member_role(
    state: State<AppState>,
    project_id: Option<String>,
    args: ChangeRoleArgs,
) -> Result<String, String> {
    let pid = resolve_pid(&state, project_id)?;
    let body = serde_json::json!({ "role": args.role });
    let path = format!(
        "/api/projects/{}/members/{}",
        pid,
        url_encode(&args.email),
    );
    cloud_patch_json(&path, &body)
}

#[derive(Deserialize)]
pub struct RemoveMemberArgs {
    pub email: String,
}

#[tauri::command]
pub fn cloud_remove_member(
    state: State<AppState>,
    project_id: Option<String>,
    args: RemoveMemberArgs,
) -> Result<String, String> {
    let pid = resolve_pid(&state, project_id)?;
    let path = format!(
        "/api/projects/{}/members/{}",
        pid,
        url_encode(&args.email),
    );
    cloud_delete(&path)
}

#[derive(Deserialize)]
pub struct CreateInvitationArgs {
    pub email: String,
    pub role: String,
}

#[tauri::command]
pub fn cloud_create_invitation(
    state: State<AppState>,
    project_id: Option<String>,
    args: CreateInvitationArgs,
) -> Result<String, String> {
    let pid = resolve_pid(&state, project_id)?;
    let body = serde_json::json!({
        "email": args.email,
        "role": args.role,
    });
    cloud_post_json(&format!("/api/projects/{}/invitations", pid), &body)
}

#[tauri::command]
pub fn cloud_list_invitations(
    state: State<AppState>,
    project_id: Option<String>,
) -> Result<String, String> {
    let pid = resolve_pid(&state, project_id)?;
    cloud_get_raw(&format!("/api/projects/{}/invitations", pid))
}

#[derive(Deserialize)]
pub struct CancelInvitationArgs {
    #[serde(rename = "invitationId")]
    pub invitation_id: String,
}

#[tauri::command]
pub fn cloud_cancel_invitation(
    state: State<AppState>,
    project_id: Option<String>,
    args: CancelInvitationArgs,
) -> Result<String, String> {
    let pid = resolve_pid(&state, project_id)?;
    let path = format!(
        "/api/projects/{}/invitations/{}",
        pid,
        url_encode(&args.invitation_id),
    );
    cloud_delete(&path)
}

#[derive(Deserialize)]
pub struct PreviewInvitationArgs {
    pub token: String,
}

#[tauri::command]
pub fn cloud_preview_invitation(args: PreviewInvitationArgs) -> Result<String, String> {
    crate::cloud_http::cloud_get_unauthed(&format!(
        "/api/invitations/{}",
        url_encode(&args.token),
    ))
}

#[derive(Deserialize)]
pub struct AcceptInvitationArgs {
    pub token: String,
    #[serde(default, rename = "displayName")]
    pub display_name: String,
}

#[tauri::command]
pub fn cloud_accept_invitation(args: AcceptInvitationArgs) -> Result<String, String> {
    let body = serde_json::json!({
        "display_name": args.display_name,
    });
    cloud_post_json(
        &format!("/api/invitations/{}/accept", url_encode(&args.token)),
        &body,
    )
}

#[tauri::command]
pub fn cloud_logout() -> Result<(), String> {
    let home = std::env::var("HOME")
        .or_else(|_| std::env::var("USERPROFILE"))
        .map_err(|_| "HOME / USERPROFILE not set".to_string())?;
    let path = std::path::Path::new(&home).join(".beacon/credentials.json");
    if path.exists() {
        std::fs::remove_file(&path)
            .map_err(|e| format!("Failed to remove credentials.json: {}", e))?;
    }
    Ok(())
}

fn resolve_pid(state: &State<AppState>, explicit: Option<String>) -> Result<String, String> {
    if let Some(pid) = explicit {
        if !pid.is_empty() {
            return Ok(pid);
        }
    }
    state
        .cloud_project_id
        .lock()
        .unwrap()
        .clone()
        .ok_or_else(|| "No cloud project selected".to_string())
}

fn url_encode(s: &str) -> String {
    let mut out = String::with_capacity(s.len());
    for b in s.bytes() {
        let ok = matches!(
            b,
            b'A'..=b'Z' | b'a'..=b'z' | b'0'..=b'9' | b'-' | b'_' | b'.' | b'~'
        );
        if ok {
            out.push(b as char);
        } else {
            out.push_str(&format!("%{:02X}", b));
        }
    }
    out
}
