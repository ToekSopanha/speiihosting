fn main() {
    // Listing the command creates the allow-pick-folder permission, so only the
    // window named in capabilities/main.json can call it.
    let manifest = tauri_build::AppManifest::new().commands(&["pick_folder"]);
    tauri_build::try_build(tauri_build::Attributes::new().app_manifest(manifest))
        .expect("could not prepare the desktop app");
}
