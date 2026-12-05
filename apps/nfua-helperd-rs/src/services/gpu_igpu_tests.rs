//! Hybrid laptops, Intel and AMD integrated graphics of `io.github.nfuaos.Gpu1`: fake sysfs trees in a
//! temporary root only.

use super::*;
use crate::testing::{ok, temp_root, Bench, MockRunner, TempRoot};

const I915: &str = "/sys/class/drm/card0";
const XE: &str = "/sys/class/drm/card0/device/tile0/gt0/freq0";
const AMD_LEVEL_FILE: &str = "/sys/class/drm/card1/device/power_dpm_force_performance_level";
const DGPU: &str = "/sys/bus/pci/devices/0000:01:00.0";

/// Every call is recorded; a card tool that answers would be an NVIDIA card that is awake.
fn no_card_tool() -> Arc<MockRunner> {
    MockRunner::new(|t, a| match t {
        Tool::Systemctl => ok(""),
        _ => Err(format!("{t:?} {a:?} could not be started")),
    })
}

fn bench(r: &TempRoot, run: &Arc<MockRunner>) -> Bench {
    Bench::new(&r.config(), Arc::new(Gpu::new(r.config(), run.clone())))
}

fn smi_calls(run: &MockRunner) -> Vec<String> {
    run.lines().into_iter().filter(|l| l.starts_with("GpuSmi")).collect()
}

/// Intel `i915`: RPn 300, RP0 1300, now 300..1300 MHz.
fn i915(r: &TempRoot) {
    r.write(&format!("{I915}/device/vendor"), "0x8086\n");
    r.write(&format!("{I915}/gt_RPn_freq_mhz"), "300\n");
    r.write(&format!("{I915}/gt_RP0_freq_mhz"), "1300\n");
    r.write(&format!("{I915}/gt_min_freq_mhz"), "300\n");
    r.write(&format!("{I915}/gt_max_freq_mhz"), "1300\n");
}

/// Intel `xe`: RPn 400, RP0 2000, now 400..2000 MHz.
fn xe(r: &TempRoot) {
    r.write(&format!("{I915}/device/vendor"), "0x8086\n");
    r.write(&format!("{XE}/rpn_freq"), "400\n");
    r.write(&format!("{XE}/rp0_freq"), "2000\n");
    r.write(&format!("{XE}/min_freq"), "400\n");
    r.write(&format!("{XE}/max_freq"), "2000\n");
}

fn amd(r: &TempRoot) {
    r.write("/sys/class/drm/card1/device/vendor", "0x1002\n");
    r.write(AMD_LEVEL_FILE, "auto\n");
}

/// A laptop with a charger online or not.
fn laptop(r: &TempRoot, plugged: bool) {
    r.write("/sys/class/power_supply/BAT0/type", "Battery\n");
    r.write("/sys/class/power_supply/AC/type", "Mains\n");
    r.write("/sys/class/power_supply/AC/online", if plugged { "1\n" } else { "0\n" });
}

/// The NVIDIA card of a hybrid laptop, sleeping or awake.
fn dgpu(r: &TempRoot, status: &str) {
    r.write("/sys/class/drm/card1/device/vendor", "0x10de\n");
    r.write("/sys/class/drm/card1/device/power/runtime_status", &format!("{status}\n"));
    r.write(&format!("{DGPU}/vendor"), "0x10de\n");
    r.write(&format!("{DGPU}/class"), "0x030200\n");
    r.write(&format!("{DGPU}/power/runtime_status"), &format!("{status}\n"));
    // Its sound function never counts.
    r.write("/sys/bus/pci/devices/0000:01:00.1/vendor", "0x10de\n");
    r.write("/sys/bus/pci/devices/0000:01:00.1/class", "0x040300\n");
    r.write("/sys/bus/pci/devices/0000:01:00.1/power/runtime_status", "active\n");
}

#[test]
fn the_intel_floor_of_each_plan() {
    for (plan, ac, battery) in [
        ("power-saver", 300, 300),
        ("balanced", 800, 300),
        ("performance", 1000, 300),
        ("max-performance", 1300, 300),
    ] {
        assert_eq!(intel_floor(plan, false, 300, 1300), ac, "{plan}");
        assert_eq!(intel_floor(plan, true, 300, 1300), battery, "{plan}");
    }
    assert_eq!(intel_floor("balanced", false, 500, 500), 500);
}

#[test]
fn a_sleeping_nvidia_card_of_a_hybrid_laptop_is_never_woken() {
    for plugged in [true, false] {
        let r = temp_root("gpu-rtd3");
        laptop(&r, plugged);
        dgpu(&r, "suspended");
        i915(&r);
        // A card tool that would answer: it must still never be started.
        let run = MockRunner::new(|t, _| match t {
            Tool::GpuSmi => ok("0, 00000000:01:00.0, Card\n"),
            _ => ok(""),
        });
        let v = bench(&r, &run).json("ApplyPowerPlan", &("balanced",));
        assert!(smi_calls(&run).is_empty(), "{:?}", run.lines());
        assert_eq!((&v["nvidia_rtd3_suspended"], &v["vendor"]), (&json!(true), &json!("intel")));
        let want = if plugged { "800" } else { "300" };
        assert_eq!(r.read(&format!("{I915}/gt_min_freq_mhz")), want);
        assert_eq!(v["intel"][0]["min_freq_mhz"], json!(want.parse::<u32>().unwrap()));
        // The boot job leaves it asleep as well (on AC power).
        let said = Mutex::new(Vec::<String>::new());
        let say = |t: &str| said.lock().unwrap().push(t.to_string());
        assert_eq!(boot_apply(r.config(), run.clone(), &say), 0);
        assert!(smi_calls(&run).is_empty());
        if plugged {
            assert!(said.lock().unwrap().iter().any(|l| l.contains("runtime D3")));
        }
    }
    // Awake, the card tool is used as before.
    let r = temp_root("gpu-rtd3-awake");
    laptop(&r, true);
    dgpu(&r, "active");
    let run = no_card_tool();
    let v = bench(&r, &run).json("ApplyPowerPlan", &("balanced",));
    assert!(!smi_calls(&run).is_empty());
    assert!(v.get("nvidia_rtd3_suspended").is_none());
    // A desktop never skips the card tool, even with a sleeping card.
    let r = temp_root("gpu-rtd3-desktop");
    dgpu(&r, "suspended");
    let run = no_card_tool();
    bench(&r, &run).json("ApplyPowerPlan", &("balanced",));
    assert!(!smi_calls(&run).is_empty());
}

#[test]
fn intel_i915_and_xe_follow_all_four_plans() {
    let cases: [(&str, [u32; 2], [u32; 2]); 4] = [
        // (plan, [i915 AC, xe AC]); on battery always the lowest.
        ("power-saver", [300, 400], [300, 400]),
        ("balanced", [800, 1200], [300, 400]),
        ("performance", [1000, 1520], [300, 400]),
        ("max-performance", [1300, 2000], [300, 400]),
    ];
    for (plan, ac, battery) in cases {
        for (i, (setup, file)) in
            [(i915 as fn(&TempRoot), format!("{I915}/gt_min_freq_mhz")), (xe, format!("{XE}/min_freq"))]
                .into_iter()
                .enumerate()
        {
            for plugged in [true, false] {
                let r = temp_root("gpu-intel");
                setup(&r);
                laptop(&r, plugged);
                let run = no_card_tool();
                let v = bench(&r, &run).json("ApplyPowerPlan", &(plan,));
                let want = if plugged { ac[i] } else { battery[i] };
                assert_eq!(r.read(&file), want.to_string(), "{plan} {i} {plugged}");
                assert_eq!((&v["vendor"], &v["on_battery"]), (&json!("intel"), &json!(!plugged)));
                assert_eq!(v["intel"][0]["driver"], if i == 0 { "i915" } else { "xe" });
            }
        }
    }
    // A floor never passes the user's lower upper limit.
    let r = temp_root("gpu-intel-max");
    i915(&r);
    r.write(&format!("{I915}/gt_max_freq_mhz"), "900\n");
    bench(&r, &no_card_tool()).json("ApplyPowerPlan", &("max-performance",));
    assert_eq!(r.read(&format!("{I915}/gt_min_freq_mhz")), "900");
}

#[test]
fn the_boot_job_tunes_amd_only_and_intel_only_computers() {
    let said = Mutex::new(Vec::<String>::new());
    let say = |t: &str| said.lock().unwrap().push(t.to_string());
    // AMD only: the level of the kept mode (snappy by default).
    for (file, want) in [
        (None, "auto"),
        (Some(r#"{"mode": "max"}"#), "high"),
        (Some(r#"{"mode": "stock"}"#), "low"),
        (Some(r#"{"mode": "snappy", "plan": "performance"}"#), "profile_standard"),
    ] {
        let r = temp_root("gpu-boot-amd");
        amd(&r);
        if let Some(f) = file {
            r.write(CLOCK_FILE, f);
        }
        assert_eq!(boot_apply(r.config(), no_card_tool(), &say), 0, "{file:?}");
        assert_eq!(r.read(AMD_LEVEL_FILE), want, "{file:?}");
    }
    // Intel only, i915 and xe: the balanced floor by default, the kept plan otherwise.
    for (setup, min) in [(i915 as fn(&TempRoot), format!("{I915}/gt_min_freq_mhz")), (xe, format!("{XE}/min_freq"))] {
        let r = temp_root("gpu-boot-intel");
        setup(&r);
        assert_eq!(boot_apply(r.config(), no_card_tool(), &say), 0);
        let balanced = r.read(&min);
        assert!(balanced == "800" || balanced == "1200", "{balanced}");
        r.write(CLOCK_FILE, r#"{"mode": "max", "plan": "max-performance"}"#);
        assert_eq!(boot_apply(r.config(), no_card_tool(), &say), 0);
        assert!(r.read(&min) == "1300" || r.read(&min) == "2000");
    }
    // A plan on an AMD-only computer is kept for the boot job.
    let r = temp_root("gpu-boot-amd-plan");
    amd(&r);
    bench(&r, &no_card_tool()).json("ApplyPowerPlan", &("max-performance",));
    r.write(AMD_LEVEL_FILE, "auto\n");
    assert_eq!(boot_apply(r.config(), no_card_tool(), &say), 0);
    assert_eq!(r.read(AMD_LEVEL_FILE), "high");
    // Nothing at all (a virtual machine): exit 0, nothing written.
    let r = temp_root("gpu-boot-vm");
    assert_eq!(boot_apply(r.config(), no_card_tool(), &say), 0);
    assert!(said.lock().unwrap().last().unwrap().contains("nothing to do"));
    assert!(!r.path(CLOCK_FILE).exists());
}
