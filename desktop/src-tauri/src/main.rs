// Release builds must not open a console window behind the app.
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::{
    fs::{self, File},
    io::{BufRead, BufReader},
    path::PathBuf,
    process::{Child, Command, Stdio},
    sync::{
        atomic::{AtomicU16, Ordering},
        Mutex,
    },
    thread,
    time::{Duration, Instant},
};

use tauri::{
    AppHandle, DragDropEvent, Manager, RunEvent, Url, WebviewUrl, WebviewWindow,
    WebviewWindowBuilder, WindowEvent,
};
use tauri_plugin_dialog::DialogExt;

/// The Python core. It exits by itself when this process closes its stdin.
struct Core(Mutex<Option<Child>>);

/// The port of our own control page. The window opens no other page, not even a hosted site.
static CORE_PORT: AtomicU16 = AtomicU16::new(0);

#[tauri::command]
async fn pick_folder(app: AppHandle) -> Option<String> {
    let folder = app.dialog().file().blocking_pick_folder()?;
    Some(folder.into_path().ok()?.to_string_lossy().into_owned())
}

fn python(app: &AppHandle) -> Result<PathBuf, String> {
    // Developers can point the window at their own environment.
    if let Some(path) = std::env::var_os("SPEII_PYTHON") {
        return Ok(path.into());
    }
    let name = if cfg!(windows) { "speii-core/python.exe" } else { "speii-core/bin/python3" };
    let path = app.path().resource_dir().map_err(|e| e.to_string())?.join(name);
    if path.is_file() {
        Ok(path)
    } else {
        Err(format!("A program file is missing: {}. Please reinstall SpeiiHosting.", path.display()))
    }
}

fn start_core(app: &AppHandle) -> Result<Url, String> {
    let logs = app.path().app_log_dir().map_err(|e| e.to_string())?;
    fs::create_dir_all(&logs).map_err(|e| e.to_string())?;
    let log = logs.join("core.log");
    let errors = File::create(&log).map_err(|e| e.to_string())?;
    let mut command = Command::new(python(app)?);
    // -I ignores PYTHONHOME and PYTHONPATH left behind by other Python installs.
    command
        .args(["-I", "-m", "speiihosting.api", "--parent"])
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(errors);
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        const CREATE_NO_WINDOW: u32 = 0x0800_0000;
        command.creation_flags(CREATE_NO_WINDOW);
    }
    let mut child = command.spawn().map_err(|e| format!("Could not start the core: {e}"))?;
    let output = child.stdout.take().ok_or("The core has no output")?;
    app.state::<Core>().0.lock().unwrap().replace(child);
    let mut line = String::new();
    BufReader::new(output).read_line(&mut line).map_err(|e| e.to_string())?;
    let address = serde_json::from_str::<serde_json::Value>(&line)
        .ok()
        .and_then(|value| value["url"].as_str().and_then(|url| Url::parse(url).ok()));
    address.ok_or_else(|| {
        let details = fs::read_to_string(&log).unwrap_or_default();
        let last = details.lines().last().unwrap_or("no details were recorded");
        format!("The hosting core did not start: {last} (log: {})", log.display())
    })
}

fn stop_core(app: &AppHandle) {
    let Some(mut child) = app.state::<Core>().0.lock().unwrap().take() else { return };
    drop(child.stdin.take());
    let deadline = Instant::now() + Duration::from_secs(3);
    while Instant::now() < deadline {
        if matches!(child.try_wait(), Ok(Some(_))) {
            return;
        }
        thread::sleep(Duration::from_millis(50));
    }
    let _ = child.kill();
}

fn call(window: &WebviewWindow, function: &str, argument: &str) {
    let argument = serde_json::Value::from(argument);
    let _ = window.eval(format!("window.{function}?.({argument})"));
}

fn main() {
    // Some graphics drivers on Linux show an empty window with this renderer.
    #[cfg(target_os = "linux")]
    if std::env::var_os("WEBKIT_DISABLE_DMABUF_RENDERER").is_none() {
        std::env::set_var("WEBKIT_DISABLE_DMABUF_RENDERER", "1");
    }
    tauri::Builder::default()
        .plugin(tauri_plugin_single_instance::init(|app, _, _| {
            if let Some(window) = app.get_webview_window("main") {
                let _ = window.unminimize();
                let _ = window.set_focus();
            }
        }))
        .plugin(tauri_plugin_dialog::init())
        .manage(Core(Mutex::new(None)))
        .invoke_handler(tauri::generate_handler![pick_folder])
        .setup(|app| {
            // Show the window at once; the core needs a moment to start.
            let window = WebviewWindowBuilder::new(app, "main", WebviewUrl::default())
                .title("SpeiiHosting")
                .icon(tauri::include_image!("icons/48x48.png"))?
                .inner_size(1080.0, 740.0)
                .min_inner_size(760.0, 560.0)
                .center()
                // Web links open in the real browser, never inside this window.
                .on_navigation(|url| {
                    url.scheme() == "tauri"
                        || url.host_str() == Some("tauri.localhost")
                        || (url.host_str() == Some("127.0.0.1")
                            && url.port() == Some(CORE_PORT.load(Ordering::Relaxed)))
                })
                .build()?;
            let handle = app.handle().clone();
            thread::spawn(move || match start_core(&handle) {
                Ok(url) => {
                    CORE_PORT.store(url.port().unwrap_or(0), Ordering::Relaxed);
                    let _ = window.navigate(url);
                }
                Err(message) => {
                    // The splash page may still be loading.
                    thread::sleep(Duration::from_millis(800));
                    call(&window, "speiiFailed", &message);
                }
            });
            Ok(())
        })
        .on_window_event(|window, event| {
            if let WindowEvent::DragDrop(DragDropEvent::Drop { paths, .. }) = event {
                if let (Some(path), Some(view)) =
                    (paths.first(), window.app_handle().get_webview_window("main"))
                {
                    call(&view, "speiiDropped", &path.to_string_lossy());
                }
            }
        })
        .build(tauri::generate_context!())
        .expect("could not start SpeiiHosting")
        .run(|app, event| {
            if let RunEvent::Exit = event {
                stop_core(app);
            }
        });
}
