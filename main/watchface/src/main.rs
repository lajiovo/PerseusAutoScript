mod pack;
mod rle;
mod spec;
mod unpack;

use std::env;
use std::path::PathBuf;

fn main() {
    let args: Vec<String> = env::args().skip(1).collect();
    if args.is_empty() {
        eprintln!(r#"{{"ok":false,"error":"Usage: watchface-tool <inspect|unpack|import-dir|pack> ..."}}"#);
        std::process::exit(1);
    }

    let res: Result<String, String> = match args[0].as_str() {
        "inspect" => {
            if args.len() < 2 {
                Err("Usage: watchface-tool inspect <bin_path>".into())
            } else {
                unpack::inspect_bin(&PathBuf::from(&args[1]))
                    .map(|s| serde_json::to_string_pretty(&s).unwrap_or_default())
            }
        }
        "unpack" => {
            if args.len() < 3 {
                Err("Usage: watchface-tool unpack <bin_path> <out_dir>".into())
            } else {
                unpack::unpack_bin(&PathBuf::from(&args[1]), &PathBuf::from(&args[2])).map(|p| {
                    serde_json::json!({
                        "ok": true,
                        "name": p.name,
                        "pkg_name": p.pkg_name,
                        "themes": p.themes.len(),
                        "width": p.width,
                        "height": p.height
                    })
                    .to_string()
                })
            }
        }
        "import-dir" => {
            if args.len() < 3 {
                Err("Usage: watchface-tool import-dir <watchface_dir> <out_dir>".into())
            } else {
                unpack::import_watchface_dir(&PathBuf::from(&args[1]), &PathBuf::from(&args[2])).map(|p| {
                    serde_json::json!({
                        "ok": true,
                        "name": p.name,
                        "pkg_name": p.pkg_name,
                        "themes": p.themes.len(),
                        "width": p.width,
                        "height": p.height
                    })
                    .to_string()
                })
            }
        }
        "pack" => {
            if args.len() < 3 {
                Err("Usage: watchface-tool pack <project_dir> <out_bin>".into())
            } else {
                let out_bin = PathBuf::from(&args[2]);
                pack::pack_project(&PathBuf::from(&args[1]), &out_bin).map(|size| {
                    serde_json::json!({
                        "ok": true,
                        "output": out_bin.to_string_lossy(),
                        "size": size
                    })
                    .to_string()
                })
            }
        }
        other => Err(format!("Unknown subcommand: {}", other)),
    };

    match res {
        Ok(out) => println!("{}", out),
        Err(err) => {
            eprintln!("{}", serde_json::json!({ "ok": false, "error": err }));
            std::process::exit(1);
        }
    }
}
