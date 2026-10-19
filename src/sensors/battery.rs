use super::types::SensorReading;

use embassy_time::{Duration, Timer};
use esp_hal::analog::adc::{Adc, AdcCalCurve, AdcConfig, AdcPin, Attenuation};
use esp_hal::peripherals::{ADC1, GPIO0};
use esp_hal::Blocking;



const DIVIDER_RATIO: f32 = 2.0;
// ponytail: one-point fit, multimeter 3.92V vs ESP 3.53V. Mostly esp-hal 1.0 misreading this
// C6's V2 calibration efuses (esp-hal#6166); recalibrate after upgrading to esp-hal >= 1.2.
const ADC_GAIN: f32 = 3.92 / 3.53;
// Worn cell tops out at 4.1V instead of 4.2V; set back to 4200.0 for a fresh one.
const BATT_FULL_MV: f32 = 4000.0;


pub struct Battery {
    adc: Adc<'static, ADC1<'static>, Blocking>,
    pin: AdcPin<GPIO0<'static>, ADC1<'static>, AdcCalCurve<ADC1<'static>>>,
}

impl Battery {
    pub fn new(adc1: ADC1<'static>, gpio0: GPIO0<'static>) -> Self {
        let mut config = AdcConfig::new();
        // 11dB attenuation -> ~3.2V full scale; the divided LiPo sits at 1.6-2.0V.
        let pin = config.enable_pin_with_cal::<_, AdcCalCurve<ADC1<'static>>>(gpio0, Attenuation::_11dB);
        let adc = Adc::new(adc1, config);
        Self { adc, pin }
    }

    pub async fn read(&mut self) -> SensorReading {
        // calibrated read returns millivolts; poll until the conversion is done
        let adc_mv = loop {
            if let Ok(mv) = self.adc.read_oneshot(&mut self.pin) {
                break mv;
            }
            Timer::after(Duration::from_millis(2)).await;
        };
        let batt_mv = adc_mv as f32 * ADC_GAIN * DIVIDER_RATIO;
        let percent = (soc_percent(batt_mv) / soc_percent(BATT_FULL_MV) * 100.0).min(100.0);
        SensorReading::Battery { percent, volts: batt_mv / 1000.0 }
    }
}

// Resting voltage of a healthy LiPo in 5% steps.
const SOC_CURVE: [(f32, f32); 21] = [
    (4200.0, 100.0),
    (4150.0, 95.0),
    (4110.0, 90.0),
    (4080.0, 85.0),
    (4020.0, 80.0),
    (3980.0, 75.0),
    (3950.0, 70.0),
    (3910.0, 65.0),
    (3870.0, 60.0),
    (3850.0, 55.0),
    (3840.0, 50.0),
    (3820.0, 45.0),
    (3800.0, 40.0),
    (3790.0, 35.0),
    (3770.0, 30.0),
    (3750.0, 25.0),
    (3730.0, 20.0),
    (3710.0, 15.0),
    (3690.0, 10.0),
    (3610.0, 5.0),
    (3270.0, 0.0),
];

fn soc_percent(batt_mv: f32) -> f32 {
    if batt_mv >= SOC_CURVE[0].0 {
        return 100.0;
    }
    SOC_CURVE
        .windows(2)
        .find(|w| batt_mv >= w[1].0)
        .map(|w| {
            let ((v_hi, p_hi), (v_lo, p_lo)) = (w[0], w[1]);
            p_lo + (batt_mv - v_lo) / (v_hi - v_lo) * (p_hi - p_lo)
        })
        .unwrap_or(0.0)
}
