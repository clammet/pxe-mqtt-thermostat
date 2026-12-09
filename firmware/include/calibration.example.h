#pragma once

// Copy to calibration.h and fill these in during commissioning.
constexpr bool calibrated = false;
constexpr int valveClosedCount = -1;       // AEAT 10-bit reading at closed
constexpr int valveOpeningCountSign = 0;   // +1 if counts increase when opening, else -1
constexpr float valveTravelDeg = 90.0f;    // Measured safe travel from closed
constexpr int motorOpeningSign = 0;        // Sign of the FOC velocity that opens the valve
constexpr float motorToValveRatio = 1.0f;  // Motor revolutions per valve revolution
constexpr float rotorElectricalZero = -1.0f;
constexpr int rotorDirection = 0;          // The reported FOC direction

constexpr float supplyVolts = 12.0f;
constexpr float motorVoltageLimit = 2.0f;
