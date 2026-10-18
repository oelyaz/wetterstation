use alloc::string::ToString;
use core::str::FromStr;
use embassy_net::{
    Config as NetConfig, Ipv4Address, Ipv4Cidr, Runner, StackResources, StaticConfigV4,
};
use embassy_time::{with_timeout, Duration, Timer};
use esp_hal::rng::Rng;
use esp_radio::wifi::{
    self, ClientConfig as WifiClientConfig, ModeConfig, ScanMethod, WifiDevice,
};
use static_cell::StaticCell;


static NETWORK_STACK: StaticCell<StackResources<3>> = StaticCell::new();
static RADIO_CONTROLLER: StaticCell<esp_radio::Controller> = StaticCell::new();

/// Runs the network stack
#[embassy_executor::task]
pub async fn net_task(mut runner: Runner<'static, WifiDevice<'static>>) {
    runner.run().await
}

pub fn init_wifi_and_net(
    peripherals_wifi: esp_hal::peripherals::WIFI<'static>,
) -> (wifi::WifiController<'static>, embassy_net::Stack<'static>, Runner<'static, WifiDevice<'static>>) {
    // wifi init
    let radio_init = esp_radio::init().unwrap();
    let radio_controller = RADIO_CONTROLLER.init(radio_init);
    let wifi_config = wifi::Config::default();

    let (mut wifi_controller, interfaces) = wifi::new(
        radio_controller,
        peripherals_wifi,
        wifi_config,
    ).unwrap();
    defmt::info!("Wifi initialized.");

    // init static stack
    let resources = NETWORK_STACK.init(StackResources::new());

    // get random network seed
    let rng = Rng::new();
    let seed = (rng.random() as u64) << 32 | (rng.random() as u64);

    // net config
    let static_ip = Ipv4Address::from_str(crate::config::STATIC_IP).unwrap();
    let gateway_ip = Ipv4Address::from_str(crate::config::GATEWAY_IP).unwrap();
    let dns_server_ip = Ipv4Address::from_str(crate::config::DNS_SERVER_IP).unwrap();
    let mut dns_servers: heapless::Vec<Ipv4Address, 3> = heapless::Vec::new();
    dns_servers.push(dns_server_ip).unwrap();

    let static_config = StaticConfigV4 {
        address: Ipv4Cidr::new(static_ip, 8),
        gateway: Some(gateway_ip),
        dns_servers,
    };
    let net_config = NetConfig::ipv4_static(static_config);

    // init network stack
    let (stack, runner) = embassy_net::new(
        interfaces.sta,
        net_config,
        resources,
        seed,
    );

    // Configure WiFi client. The esp-radio defaults are very aggressive:
    // beacon_timeout=6 (~600ms) drops the link on a microwave burst, and
    // scan_method=Fast only probes the last channel — if the AP reboots on
    // a new channel we never find it again. Loosen both.
    let client_config = ModeConfig::Client(
        WifiClientConfig::default()
            .with_ssid(crate::config::SSID.to_string())
            .with_password(crate::config::PASSWORD.to_string())
            .with_beacon_timeout(30)
            .with_scan_method(ScanMethod::AllChannels)
            .with_failure_retry_cnt(3),
    );
    wifi_controller.set_config(&client_config).unwrap();

    // Let the radio sleep between DTIM beacons instead of running RX full-on
    // (default is PowerSaveMode::None). Biggest single power win while the
    // connection stays up; only costs incoming-packet latency we don't care about.
    wifi_controller
        .set_power_saving(wifi::PowerSaveMode::Maximum)
        .unwrap();

    (wifi_controller, stack, runner)
}

/// Bounds each blocking step: without it `connect_async()` can await an event
/// that never fires if the driver wedges, hanging the whole cycle.
const CONNECT_TIMEOUT: Duration = Duration::from_secs(20);

/// One-shot bring-up for a deep-sleep cycle: start the radio, associate, and
/// wait for the stack to come up. Returns false on any failure so the caller
/// can just sleep and retry on the next wake.
pub async fn connect(
    controller: &mut wifi::WifiController<'static>,
    stack: embassy_net::Stack<'static>,
) -> bool {
    if let Err(e) = controller.start_async().await {
        defmt::error!("WiFi start failed: {:?}", defmt::Debug2Format(&e));
        return false;
    }

    match with_timeout(CONNECT_TIMEOUT, controller.connect_async()).await {
        Ok(Ok(())) => defmt::info!("WiFi connected successfully!"),
        other => {
            defmt::error!("WiFi association failed: {:?}", defmt::Debug2Format(&other));
            return false;
        }
    }

    with_timeout(CONNECT_TIMEOUT, async {
        while !stack.is_config_up() {
            Timer::after(Duration::from_millis(100)).await;
        }
    })
    .await
    .is_ok()
}
