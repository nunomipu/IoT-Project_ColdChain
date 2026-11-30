#ifndef __TINYML_MODEL_H__
#define __TINYML_MODEL_H__

// TinyML decision tree (depth=4, leaves=10)
// Accuracy: 98.00%, Macro F1: 97.71%

#include <Arduino.h>
#include <stdint.h>

static inline const char* get_tinyml_label(int class_id) {
    switch (class_id) {
        case 0: return "NORMAL_OPERATION";
        case 1: return "VALID_CARGO_LOADING";
        case 2: return "ALARM_DOOR_AJAR_LEAK";
        case 3: return "ALARM_COMPRESSOR_DEGRADATION";
        default: return "UNKNOWN";
    }
}

static inline int run_tinyml_inference(
    float temp_c,
    float humidity_pct,
    float door_dist_cm,
    float light_lux,
    int pir_motion,
    float vib_rms,
    uint32_t* infer_time_us
) {
    volatile float v_temp_c = temp_c;
    volatile float v_humidity_pct = humidity_pct;
    volatile float v_door_dist_cm = door_dist_cm;
    volatile float v_light_lux = light_lux;
    volatile int   v_pir_motion = pir_motion;
    volatile float v_vib_rms = vib_rms;
    volatile int   predicted_class = 0;

    uint32_t t_start = micros();
    for (int iter = 0; iter < 100; ++iter) {
        if (v_temp_c <= 3.7350f) {
            if (v_vib_rms <= 0.3205f) {
                if (v_temp_c <= 3.4850f) {
                    predicted_class = 0; // NORMAL_OPERATION
                }
                else {
                    if (v_door_dist_cm <= 12.6650f) {
                        predicted_class = 0; // NORMAL_OPERATION
                    }
                    else {
                        predicted_class = 1; // VALID_CARGO_LOADING
                    }
                }
            }
            else {
                if (v_light_lux <= 174.8500f) {
                    predicted_class = 3; // ALARM_COMPRESSOR_DEGRADATION
                }
                else {
                    predicted_class = 0; // NORMAL_OPERATION
                }
            }
        }
        else {
            if (v_pir_motion <= 0.5000f) {
                if (v_door_dist_cm <= 8.8700f) {
                    predicted_class = 3; // ALARM_COMPRESSOR_DEGRADATION
                }
                else {
                    if (v_light_lux <= 274.4500f) {
                        predicted_class = 2; // ALARM_DOOR_AJAR_LEAK
                    }
                    else {
                        predicted_class = 0; // NORMAL_OPERATION
                    }
                }
            }
            else {
                if (v_light_lux <= 267.7000f) {
                    predicted_class = 1; // VALID_CARGO_LOADING
                }
                else {
                    predicted_class = 0; // NORMAL_OPERATION
                }
            }
        }
    }
    uint32_t total_us = micros() - t_start;

    if (infer_time_us != nullptr) {
        *infer_time_us = total_us;
    }
    return predicted_class;
}

#endif // __TINYML_MODEL_H__
