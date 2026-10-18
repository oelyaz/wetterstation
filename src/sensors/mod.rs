pub mod types;
pub mod tsl2591;
pub mod bme280;
pub mod battery;

pub use types::{SensorReading, SensorError, I2cSensor};

use tsl2591::TSL2591;
use bme280::BME280Builder;
use battery::Battery;

use esp_hal::{i2c::master::{Config, I2c}, peripherals::{ADC1, GPIO0, GPIO22, GPIO23, I2C0}};
use heapless::Vec;

const BME280_ADDRESS: u8 = 0x76;
const TSL2591_ADDRESS: u8 = 0x29;


pub async fn read_all(
    i2c0: I2C0<'static>,
    sda_pin: GPIO22<'static>,
    scl_pin: GPIO23<'static>,
    adc1: ADC1<'static>,
    battery_pin: GPIO0<'static>,
) -> Vec<SensorReading, 4> {
    let mut readings = Vec::new();

    let mut battery = Battery::new(adc1, battery_pin);
    let _ = readings.push(battery.read().await);

    let mut i2c = I2c::new(i2c0, Config::default())
        .unwrap()
        .with_sda(sda_pin)
        .with_scl(scl_pin);

    // Skip a sensor that fails to init/read instead of panicking, so one bad
    // device still lets the rest of the cycle publish.
    let light_sensor = TSL2591 { address: TSL2591_ADDRESS };
    if light_sensor.init_sensor(&mut i2c).await.is_ok() {
        if let Ok(reading) = light_sensor.read_sensor(&mut i2c).await {
            let _ = readings.push(reading);
        }
    } else {
        defmt::error!("could not initialize light-sensor");
    }

    let climate_sensor_builder = BME280Builder { address: BME280_ADDRESS };
    match climate_sensor_builder.init_sensor(&mut i2c).await {
        Ok(climate_sensor) => {
            if let Ok(reading) = climate_sensor.read_sensor(&mut i2c).await {
                let _ = readings.push(reading);
            }
        }
        Err(_) => defmt::error!("could not initialize climate-sensor"),
    }

    readings
}
