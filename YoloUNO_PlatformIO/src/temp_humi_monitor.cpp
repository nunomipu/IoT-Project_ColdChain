#include "temp_humi_monitor.h"
#include "config.h"

DHT20 dht20;
LiquidCrystal_I2C lcd(LCD_I2C_ADDR, LCD_COLS, LCD_ROWS);

void temp_humi_monitor(void *pvParameters) {
    (void)pvParameters;
    Wire.begin(11, 12);
    Serial.begin(115200);
    dht20.begin(11, 12);

    while (1) {
        if (dht20.read() == DHT20_OK) {
            float temperature = dht20.getTemperature();
            float humidity    = dht20.getHumidity();

            if (!isnan(temperature) && !isnan(humidity)) {
                glob_temperature = temperature;
                glob_humidity = humidity;

                Serial.print("Humidity: ");
                Serial.print(humidity);
                Serial.print("%  Temperature: ");
                Serial.print(temperature);
                Serial.println("°C");
            }
        } else {
            Serial.println("Failed to read from DHT sensor!");
        }

        vTaskDelay(5000 / portTICK_PERIOD_MS);
    }
}
