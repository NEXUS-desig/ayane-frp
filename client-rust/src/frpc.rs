use crate::config::data_dir;
use flate2::read::GzDecoder;
use std::io::{Cursor, Read};
use std::path::{Path, PathBuf};
use std::time::Duration;
use tar::Archive;
use zip::ZipArchive;

pub const FRP_VER: &str = "0.61.0";

pub fn frpc_path() -> PathBuf {
    let name = if cfg!(windows) { "frpc.exe" } else { "frpc" };
    data_dir().join(name)
}

fn arch_tag() -> &'static str {
    match std::env::consts::ARCH {
        "x86_64" => "amd64",
        "aarch64" => "arm64",
        "arm" => "arm",
        "x86" => "386",
        other => other,
    }
}

fn frp_asset() -> (String, bool) {
    let arch = arch_tag();
    if cfg!(windows) {
        (format!("frp_{FRP_VER}_windows_{arch}.zip"), true)
    } else if cfg!(target_os = "macos") {
        (format!("frp_{FRP_VER}_darwin_{arch}.tar.gz"), false)
    } else {
        (format!("frp_{FRP_VER}_linux_{arch}.tar.gz"), false)
    }
}

pub fn ensure_frpc() -> Result<PathBuf, String> {
    let path = frpc_path();
    if path.is_file() {
        return Ok(path);
    }
    let (asset, is_zip) = frp_asset();
    let base = format!("https://github.com/fatedier/frp/releases/download/v{FRP_VER}/{asset}");
    let urls = [
        format!("https://ghfast.top/{base}"),
        format!("https://ghproxy.net/{base}"),
        format!("https://gh-proxy.com/{base}"),
        base,
    ];
    std::fs::create_dir_all(data_dir()).map_err(|error| error.to_string())?;
    let client = reqwest::blocking::Client::builder()
        .timeout(Duration::from_secs(180))
        .build()
        .map_err(|error| error.to_string())?;
    for url in urls {
        let Ok(response) = client.get(&url).send() else {
            continue;
        };
        if !response.status().is_success() {
            continue;
        }
        let Ok(bytes) = response.bytes() else {
            continue;
        };
        let extracted = if is_zip {
            extract_zip(&bytes, &path)
        } else {
            extract_tar(&bytes, &path)
        };
        if extracted {
            #[cfg(unix)]
            {
                use std::os::unix::fs::PermissionsExt;
                let _ = std::fs::set_permissions(&path, std::fs::Permissions::from_mode(0o755));
            }
            return Ok(path);
        }
    }
    Err(format!(
        "frpc 下载失败，请手动把 frpc 放到 {}",
        path.display()
    ))
}

fn extract_zip(bytes: &[u8], destination: &Path) -> bool {
    let Ok(mut archive) = ZipArchive::new(Cursor::new(bytes)) else {
        return false;
    };
    for index in 0..archive.len() {
        let Ok(mut entry) = archive.by_index(index) else {
            continue;
        };
        let name = entry.name().to_string();
        let is_target = if cfg!(windows) {
            name.ends_with("frpc.exe")
        } else {
            name.ends_with("/frpc")
        };
        if is_target {
            let mut output = Vec::new();
            if entry.read_to_end(&mut output).is_ok() {
                return std::fs::write(destination, output).is_ok();
            }
        }
    }
    false
}

fn extract_tar(bytes: &[u8], destination: &Path) -> bool {
    let mut archive = Archive::new(GzDecoder::new(Cursor::new(bytes)));
    let Ok(entries) = archive.entries() else {
        return false;
    };
    for entry in entries.flatten() {
        let path = entry
            .path()
            .map(|value| value.to_string_lossy().to_string())
            .unwrap_or_default();
        if path.ends_with("/frpc") || path == "frpc" {
            let mut entry = entry;
            let mut output = Vec::new();
            if entry.read_to_end(&mut output).is_ok() {
                return std::fs::write(destination, output).is_ok();
            }
        }
    }
    false
}
