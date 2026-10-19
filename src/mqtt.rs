use core::str::FromStr;
use heapless::String;
use core::fmt::Write;
use embassy_net::{tcp::TcpSocket, Ipv4Address};
use embassy_time::{with_timeout, Duration, Timer};
use rust_mqtt::{
    buffer::AllocBuffer,
    client::{
        options::{ConnectOptions, PublicationOptions},
        Client,
    },
    config::KeepAlive,
    types::{MqttString, QoS, TopicName},
    Bytes,
};
use smoltcp::wire::IpAddress;
use static_cell::StaticCell;
use crate::sensors;

static RX_BUFFER: StaticCell<[u8; 4096]> = StaticCell::new();
static TX_BUFFER: StaticCell<[u8; 4096]> = StaticCell::new();

const PUBLISH_TIMEOUT: Duration = Duration::from_secs(10);

/// Connects to the broker, publishes one reading per topic, and returns. On any
/// connection error it logs and bails — main just sleeps and retries next wake.
pub async fn publish_once(stack: embassy_net::Stack<'static>, readings: &[sensors::SensorReading]) {
    let rx_buffer = RX_BUFFER.init([0; 4096]);
    let tx_buffer = TX_BUFFER.init([0; 4096]);

    let broker_ip = Ipv4Address::from_str(crate::config::MQTT_BROKER_IP).unwrap();
    let broker_address = embassy_net::IpEndpoint::new(IpAddress::Ipv4(broker_ip), 1883);

    let connect_options = ConnectOptions {
        keep_alive: KeepAlive::Seconds(30),
        session_expiry_interval: Default::default(),
        user_name: None,
        password: None,
        clean_start: true,
        will: None,
    };

    let mut socket = TcpSocket::new(stack, rx_buffer, tx_buffer);
    if socket.connect(broker_address).await.is_err() {
        defmt::error!("TCP connect to broker failed");
        return;
    }

    let mut buffer = AllocBuffer;
    let mut client: Client<'_, TcpSocket<'_>, _, 1024, 1024, 1> = Client::new(&mut buffer);
    let device_str = MqttString::from_slice("wetterstation").unwrap();
    if client.connect(socket, &connect_options, Some(device_str)).await.is_err() {
        defmt::error!("MQTT handshake failed");
        return;
    }
    defmt::info!("Connected to broker.");

    for reading in readings {
        let topic_str;
        let mut payload_buf: String<64> = String::new();

        match reading {
            sensors::SensorReading::Light { lux } => {
                topic_str = "wetterstation/balkon/licht";
                write!(&mut payload_buf, "{{\"lux\": {:.1}}}", lux).unwrap();
            }
            sensors::SensorReading::Climate { temperature, pressure, humidity } => {
                topic_str = "wetterstation/balkon/klima";
                write!(&mut payload_buf, "{{\"celsius\": {:.1}, \"%rh\": {:.1}, \"hpa\": {:.1}}}", temperature, humidity, pressure).unwrap();
            }
            sensors::SensorReading::Gas { co2 } => {
                topic_str = "wetterstation/balkon/gas";
                write!(&mut payload_buf, "{{\"co2\": {:.1}}}", co2).unwrap();
            }
            sensors::SensorReading::WindSpeed { speed } => {
                topic_str = "wetterstation/balkon/wind";
                write!(&mut payload_buf, "{{\"m/s\": {:.1}}}", speed).unwrap();
            }
            sensors::SensorReading::Battery { percent, volts } => {
                topic_str = "wetterstation/balkon/akku";
                write!(&mut payload_buf, "{{\"percent\": {:.1}, \"volts\": {:.2}}}", percent, volts).unwrap();
            }
        };

        let topic = unsafe {
            TopicName::new_unchecked(MqttString::from_slice(topic_str).unwrap())
        };
        let payload = Bytes::from(payload_buf.as_bytes());
        let publication_options = PublicationOptions {
            retain: false,
            topic,
            qos: QoS::AtMostOnce,
        };

        match with_timeout(PUBLISH_TIMEOUT, client.publish(&publication_options, payload)).await {
            Ok(Ok(_)) => defmt::info!("Published to MQTT: {} -> {}", topic_str, payload_buf.as_str()),
            _ => {
                defmt::error!("MQTT publish failed for {}", topic_str);
                return;
            }
        }
    }

    // QoS0 publishes only sit in the TCP tx buffer until net_task transmits them;
    // give it time to drain before main deep-sleeps and tears the socket down.
    Timer::after(Duration::from_millis(200)).await;
}
