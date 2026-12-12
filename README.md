# floor-heating-controller
esphome firmware for [esp32_8ch_motor_shield](https://github.com/nliaudat/esp32_8ch_motor_shield/)


#install esphome
```
pip install --upgrade esphome
```

#Preparation
* Check the [wiki](https://github.com/nliaudat/floor-heating-controller/wiki)
* Adapt config.yaml to your needs
* Adapt sensor_temperature.yaml with your temperature sensors
* Copy secrets.yaml.example to secrets.yaml, then adapt wifi.yaml + secrets.yaml
* The other modules (boards, heating channel templates, sensors, logger, ...) are in the `packages/` folder

#1st time upload : 
* Detach the ESP32 board from the shield and connect it the through usb
* for flashing : press boot button for 2-3 seconds before the serial connection initialize
* After OTA update, the EN (reset) button must be pressed to run firmware
* do not use gpio12 (MTDI)
* the future binary upload will go trough OTA wireless

#compile to check for errors
```
esphome compile config.yaml
```

#compile & upload
```
esphome run config.yaml
```


## Using ESPHome Builder (Home Assistant add-on)
Start from [esphomebuilder.yaml](esphomebuilder.yaml) : it pulls this repository as a remote package. The required secrets are listed at the top of the file.

## Thermal performance indicators
[docs/thermal_performance_indicators.md](docs/thermal_performance_indicators.md) describes the indicators, with references, the Home Assistant package in `homeassistant/` and the script in `tools/` that computes them from recorded data.

## Using ESPNOW for the pump controller
The pump control is disabled by default : uncomment `pump_control` in config.yaml and set `pump_mac_address`.

Add the following to your esp relay config:

``` yaml
espnow:
  peers:
    - "{MAC ADDRESS OF THE FLOOR HEATING CONTROLLER}"
  auto_add_peer: False
  on_receive:
    - lambda: |-
        std::string received_data((const char*)data, size);
        ESP_LOGI("espnow", "Received ESP-NOW message: %s", received_data.c_str());

        if (received_data == "PUMP_ON") {
          id(relay).turn_on();
          ESP_LOGI("espnow", "ESP-NOW: Executed PUMP_ON command.");
        } else if (received_data == "PUMP_OFF") {
          id(relay).turn_off();
          ESP_LOGI("espnow", "ESP-NOW: Executed PUMP_OFF command.");
        }
```       
