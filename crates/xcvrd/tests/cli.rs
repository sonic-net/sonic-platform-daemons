use std::process::Command;

#[test]
fn help_does_not_inject_optional_manager_flags() {
    let output = Command::new(env!("CARGO_BIN_EXE_xcvrd"))
        .arg("--help")
        .output()
        .unwrap();
    assert!(output.status.success());
    let stdout = String::from_utf8_lossy(&output.stdout);
    assert!(stdout.starts_with("usage: xcvrd"));
    assert!(stdout.contains("--skip_cpo_mgr"));
    assert!(stdout.contains("--platform-api"));
    assert!(
        output.stderr.is_empty(),
        "help unexpectedly changed the launch arguments: {}",
        String::from_utf8_lossy(&output.stderr)
    );
}

#[test]
fn platform_api_flag_is_accepted_and_invalid_value_exits_2() {
    let ok_help = Command::new(env!("CARGO_BIN_EXE_xcvrd"))
        .args(["--platform-api", "pyo3", "--help"])
        .output()
        .unwrap();
    assert!(
        ok_help.status.success(),
        "--platform-api pyo3 should be accepted without usage error: stderr={}",
        String::from_utf8_lossy(&ok_help.stderr)
    );

    let ok_inline = Command::new(env!("CARGO_BIN_EXE_xcvrd"))
        .args(["--platform-api=native", "--help"])
        .output()
        .unwrap();
    assert!(
        ok_inline.status.success(),
        "--platform-api=native should be accepted without usage error: stderr={}",
        String::from_utf8_lossy(&ok_inline.stderr)
    );

    let bad = Command::new(env!("CARGO_BIN_EXE_xcvrd"))
        .args(["--platform-api", "invalid"])
        .output()
        .unwrap();
    assert_eq!(bad.status.code(), Some(2));
    assert!(String::from_utf8_lossy(&bad.stderr).contains("--platform-api"));
}
