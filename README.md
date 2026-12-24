# ⚡ Smart Transformer Monitoring System

### IoT-Based Real-Time Monitoring and Intelligent Fault Detection

<p align="center">
  <img src="https://img.shields.io/badge/Domain-IoT%20%7C%20Embedded%20Systems-0EA5E9?style=for-the-badge" />
  <img src="https://img.shields.io/badge/Controller-ESP32-blue?style=for-the-badge" />
  <img src="https://img.shields.io/badge/Backend-FastAPI-009688?style=for-the-badge" />
  <img src="https://img.shields.io/badge/Frontend-HTML%20%7C%20CSS%20%7C%20JS-orange?style=for-the-badge" />
</p>

---

## 📌 About the Project

The **Smart Transformer Monitoring System** is an IoT-based solution designed to monitor important transformer operating parameters such as temperature, voltage and current in real time.

The system uses an ESP32 microcontroller integrated with multiple sensors to collect operating data and transmit it through Wi-Fi connectivity.

A web-based monitoring dashboard provides visualization of sensor readings, while an alert mechanism helps identify abnormal operating conditions.

The project also explores Machine Learning techniques to support intelligent fault detection and predictive maintenance.

## 🎯 Objectives

- Monitor transformer temperature, voltage and current continuously.
- Collect sensor data using the ESP32 microcontroller.
- Transmit sensor readings through Wi-Fi.
- Display real-time monitoring information on a web dashboard.
- Identify abnormal operating conditions.
- Generate alerts when configured thresholds are exceeded.
- Explore Machine Learning for intelligent fault detection.
- Improve transformer monitoring and maintenance efficiency.

## 🛠️ Hardware Components

| S.No | Component | Purpose |
|---|---|---|
| 1 | ESP32 DevKit V1 | Main microcontroller |
| 2 | DS18B20 Temperature Sensor | Temperature measurement |
| 3 | ACS712 Current Sensor | Current measurement |
| 4 | Voltage Sensor | Voltage measurement |
| 5 | 0.96-inch OLED Display | Displays sensor readings |
| 6 | 10kΩ Resistor | Voltage divider / interfacing |
| 7 | 220Ω Resistor | Circuit interfacing |
| 8 | Power Supply | Provides operating power |
| 9 | Connecting Wires | Hardware connections |

## 💻 Software and Technologies

| Technology | Application |
|---|---|
| Arduino IDE | ESP32 programming |
| Embedded C/C++ | Microcontroller programming |
| HTML | Frontend structure |
| CSS | Frontend styling |
| JavaScript | Dashboard functionality |
| Python | Backend programming |
| FastAPI | Backend API development |
| Supabase | Database integration |
| Wi-Fi | Wireless communication |
| Machine Learning | Intelligent fault detection |

## ⚙️ System Architecture

```text
          TRANSFORMER
               |
               ▼
       SENSOR MODULES
    ┌──────────┼──────────┐
    │          │          │
 Temperature  Current   Voltage
   DS18B20    ACS712    Sensor
    │          │          │
    └──────────┼──────────┘
               |
               ▼
        ESP32 CONTROLLER
               |
               ▼
        WI-FI COMMUNICATION
               |
               ▼
         FASTAPI BACKEND
               |
               ▼
       SUPABASE DATABASE
               |
         ┌─────┴─────┐
         ▼           ▼
    WEB DASHBOARD  ALERT SYSTEM
         |           |
         ▼           ▼
   LIVE MONITORING  NOTIFICATIONS
         
         MACHINE LEARNING
       INTELLIGENT FAULT
          DETECTION
```

## 🔄 Working Principle

**Step 1 – Data Collection**

The DS18B20, ACS712 and voltage sensor collect transformer operating parameters.

**Step 2 – Data Processing**

The ESP32 microcontroller receives and processes the sensor readings.

**Step 3 – Wireless Communication**

The ESP32 transmits the collected readings through Wi-Fi connectivity.

**Step 4 – Backend Processing**

The FastAPI backend receives and processes incoming sensor data.

**Step 5 – Database Storage**

Supabase is used to store and manage monitoring information.

**Step 6 – Dashboard Visualization**

The web dashboard displays temperature, voltage and current readings.

**Step 7 – Alert Generation**

The alert mechanism checks configured thresholds and generates notifications for abnormal operating conditions.

**Step 8 – Intelligent Fault Detection**

Machine Learning techniques are explored to identify abnormal patterns and support future predictive maintenance.

## ✨ Key Features

- 🌡️ Real-time temperature monitoring.
- ⚡ Voltage monitoring.
- 🔌 Current monitoring.
- 📡 ESP32-based wireless communication.
- 📊 Web-based monitoring dashboard.
- 🗄️ Sensor data storage.
- 🚨 Abnormal-condition alerts.
- 🤖 Machine Learning-based fault detection exploration.
- 📱 Remote monitoring through a web interface.

## 📁 Project Structure

```text
Smart-Transformer-Monitoring-System/
│
├── firmware/
│   └── esp32_code/
│       └── transformer_monitor.ino
│
├── backend/
│   ├── app/
│   │   ├── main.py
│   │   └── routes/
│   └── requirements.txt
│
├── frontend/
│   ├── index.html
│   ├── css/
│   ├── js/
│   └── assets/
│
├── machine-learning/
│   ├── dataset/
│   ├── models/
│   └── training/
│
├── images/
│   ├── hardware-setup.jpg
│   ├── dashboard.png
│   └── workflow.png
│
├── docs/
│   └── project-documentation.pdf
│
└── README.md
```

*Note: This is a suggested repository structure. Update the filenames and folders to match your actual implementation.*

## 🚀 Installation and Setup

### 1. Clone the Repository

```bash
git clone https://github.com/your-username/Smart-Transformer-Monitoring-System.git
```

### 2. Navigate to the Project

```bash
cd Smart-Transformer-Monitoring-System
```

### 3. ESP32 Setup

- Open Arduino IDE.
- Install ESP32 board support.
- Install the required sensor libraries.
- Configure Wi-Fi credentials.
- Connect the sensors to the ESP32.
- Upload the firmware.

### 4. Backend Setup

Install Python dependencies:

```bash
pip install -r backend/requirements.txt
```

Run the FastAPI server using the appropriate application entry point:

```bash
uvicorn app.main:app --reload
```

### 5. Frontend Setup

Open the frontend `index.html` file in a browser or run it using a local development server.

Configure the backend API endpoint and database connection according to your environment.

## 🔮 Future Enhancements

- Advanced Machine Learning-based fault classification.
- Predictive transformer maintenance.
- Historical sensor data analysis.
- Multiple transformer monitoring.
- Improved fault severity identification.
- Enhanced mobile monitoring interface.
- Advanced notification and reporting system.

## 🎓 Applications

- Electrical substations.
- Power distribution systems.
- Industrial transformer monitoring.
- Smart grid infrastructure.
- Electrical maintenance systems.

## 👩‍💻 Project Team

**Department of Electronics and Communication Engineering**

**VSB Engineering College, Karur**

| S.No | Team Member |
|---|---|
| 1 | Suhita |
| 2 | Swetha |
| 3 | Sowmiya |
| 4 | Jothshana |

## 🏁 Conclusion

The Smart Transformer Monitoring System aims to provide an efficient IoT-based solution for continuous transformer parameter monitoring.

By integrating ESP32, sensor technology, wireless communication, backend processing and web-based visualization, the system supports improved monitoring and early identification of abnormal operating conditions.

The integration of Machine Learning can further enhance intelligent fault detection and predictive maintenance capabilities.

---

<p align="center">
  <b>⚡ SMART MONITORING | REAL-TIME DATA | INTELLIGENT FAULT DETECTION ⚡</b>
</p>

<p align="center">
  Made with ❤️ by the ECE Project Team
</p>
