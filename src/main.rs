#![no_std]
#![no_main]
esp_bootloader_esp_idf::esp_app_desc!();
extern crate alloc;

pub mod config;
pub mod network;
pub mod mqtt;
pub mod sensors;

use core::panic::PanicInfo;
use core::time::Duration as SleepDuration;
use defmt_rtt as _;
use embassy_executor::Spawner;
use esp_hal::{
    interrupt::software::SoftwareInterruptControl,
    rtc_cntl::{sleep::TimerWakeupSource, Rtc, RwdtStage},
    timer::timg::TimerGroup,
    Config,
};

const SLEEP_SECS: u64 = 120;

#[panic_handler]
fn panic(info: &PanicInfo) -> ! {
    defmt::error!("Panic! {}", defmt::Display2Format(info));
    // Spin briefly so the defmt-rtt log has a chance to drain before we reset.
    for _ in 0..10_000_000 {
        core::hint::spin_loop();
    }
    esp_hal::system::software_reset()
}

#[esp_rtos::main]
async fn main(spawner: Spawner) -> !{
    // create a 120KB memory pool and register it globally
    esp_alloc::heap_allocator!(size: 120 * 1024);

    // get peripherals
    let peripherals = esp_hal::init(Config::default());
    // start esp_rtos scheduler
    let timg0 = TimerGroup::new(peripherals.TIMG0);
    let software_interrupts = SoftwareInterruptControl::new(peripherals.SW_INTERRUPT);
    esp_rtos::start(timg0.timer0, software_interrupts.software_interrupt0);

    // Backstop for the active window only: if bring-up wedges, reset and retry
    // the cycle. Disabled before deep sleep further down. TIMG0 is owned by
    // esp_rtos, so we use the RTC watchdog.
    let mut rtc = Rtc::new(peripherals.LPWR);
    rtc.rwdt.set_timeout(RwdtStage::Stage0, esp_hal::time::Duration::from_secs(60));
    rtc.rwdt.enable();

    let (mut wifi_controller, stack, runner) = network::init_wifi_and_net(peripherals.WIFI);
    spawner.spawn(network::net_task(runner)).unwrap();

    if network::connect(&mut wifi_controller, stack).await {
        let readings = sensors::read_all(
            peripherals.I2C0,
            peripherals.GPIO22,
            peripherals.GPIO23,
            peripherals.ADC1,
            peripherals.GPIO0,
        )
        .await;
        mqtt::publish_once(stack, &readings).await;
    } else {
        defmt::warn!("WiFi bring-up failed, sleeping to retry next cycle");
    }

    // RWDT lives in the RTC domain and would fire mid-sleep; disable it before
    // entering deep sleep. Wake-up is a full chip reset, so this never returns.
    rtc.rwdt.disable();
    defmt::info!("Deep sleeping for {}s", SLEEP_SECS);
    rtc.sleep_deep(&[&TimerWakeupSource::new(SleepDuration::from_secs(SLEEP_SECS))]);
}