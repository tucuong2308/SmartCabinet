import tkinter as tk

import pigpio

from config import (WIEGAND_GPIO_0, WIEGAND_GPIO_1, WIEGAND_CHECK_PARITY, DEBUG_MODE,
                    DOOR_GPIO_PINS, DOOR_CLOSED_LEVEL, DOOR_DEBOUNCE_MS, ARDUINO_CLOSE_CMD,
                    DOOR_LAMP_GPIO, DOOR_LAMP_BLINK_AFTER_S, DOOR_LAMP_BLINK_PERIOD_S, DOOR_LAMP_ACTIVE_LEVEL,
                    ARDUINO_OPEN_CMD, MEGA_LOCK_INSTALLED, RIM_LOCK_GPIO, RIM_LOCK_ACTIVE_LEVEL, RIM_LOCK_UNLOCK_TIMEOUT_S)
from gui import SmartCabinetApp
from hardware import WiegandReader, UHFListener, ArduinoSerialBridge, DoorSensorGPIO, DoorLamp, RimLock, LockSender


def main():
    print("Khởi tạo hệ thống Smart Cabinet...")
    if DEBUG_MODE:
        print("⚠️ DEBUG_MODE = True: phím test đang bật, KHÔNG dùng cấu hình này khi triển khai.")

    pi = pigpio.pi()
    root = tk.Tk()
    app = SmartCabinetApp(root)
    root.protocol("WM_DELETE_WINDOW", app.exit_app)

    # Cửa lấy từ GPIO Pi (DOOR_GPIO_PINS) hay từ Arduino — KHÔNG bao giờ cả hai,
    # vì Mega không còn nối reed sẽ luôn báo DOOR=OPEN và ghi đè trạng thái thật.
    door_from_gpio = bool(DOOR_GPIO_PINS)

    # Đèn báo cửa (GPIO): sáng khi cửa mở, nhấp nháy khi mở quá lâu
    door_lamp = None
    if DOOR_LAMP_GPIO is not None and pi.connected:
        door_lamp = DoorLamp(pi, DOOR_LAMP_GPIO, blink_after_s=DOOR_LAMP_BLINK_AFTER_S,
                             blink_period_s=DOOR_LAMP_BLINK_PERIOD_S, active_level=DOOR_LAMP_ACTIVE_LEVEL)

    # Khóa rim lock (GPIO, relay): nhả khi quẹt thẻ hợp lệ, khóa khi cửa đóng (cả 2 reed đều đóng)
    rim_lock = None
    if RIM_LOCK_GPIO is not None:
        if pi.connected:
            rim_lock = RimLock(pi, RIM_LOCK_GPIO, active_level=RIM_LOCK_ACTIVE_LEVEL,
                               unlock_timeout_s=RIM_LOCK_UNLOCK_TIMEOUT_S)
        else:
            print("❌ pigpio chưa kết nối: KHÔNG điều khiển được khóa rim lock (chạy `sudo pigpiod`).")

    def on_door(is_open):
        if rim_lock:
            rim_lock.set_door_open(is_open)   # khóa ngay khi cửa đóng, trước khi GUI xử lý
        app.handle_door_change(is_open)
        if door_lamp:
            door_lamp.set_open(is_open)

    # 1. Arduino Mega 2560 (khóa, lệnh OPEN; cửa nếu không dùng GPIO).
    #    Bản chỉ RFID: không nối on_sensor_change -> các dòng S1..S30 Mega vẫn gửi bị bỏ qua.
    arduino_bridge = ArduinoSerialBridge(
        on_door_change=None if door_from_gpio else on_door,
        on_status_change=app.set_arduino_status,
        # Đã tháo khóa của Mega: relay của Mega không còn khóa gì, bỏ qua RELAY=ON/OFF
        on_relay_change=app.handle_relay_change if MEGA_LOCK_INSTALLED else None,
    )
    # OPEN / CLOSED tới cả Mega lẫn rim lock; có rim lock thì mất Arduino vẫn mở được tủ
    app.set_arduino_sender(LockSender(arduino_bridge.send_command, rim_lock,
                                      open_cmd=ARDUINO_OPEN_CMD, close_cmd=ARDUINO_CLOSE_CMD))
    arduino_bridge.start()

    # 2. Đầu đọc UHF (evdev, có grab + tự kết nối lại).
    #    Gửi MỌI mã về GUI; GUI tra danh sách thiết bị để biết là tem thiết bị hay thẻ nhân viên
    #    (tem thiết bị có thể toàn chữ số, VD "05617626", nên không phân loại theo định dạng được).
    uhf_listener = UHFListener(
        on_tag_scanned=app.handle_uhf_code,
        on_employee_scanned=None,
        on_status_change=app.set_rfid_status,
    )
    uhf_listener.start()

    # 3. Đầu đọc thẻ nhân viên Wiegand (GPIO)
    reader = None
    if pi.connected:
        reader = WiegandReader(
            pi, gpio_0=WIEGAND_GPIO_0, gpio_1=WIEGAND_GPIO_1,
            callback=app.handle_employee_scan, check_parity=WIEGAND_CHECK_PARITY,
        )
        app.set_wiegand_status(True)
    else:
        app.set_wiegand_status(False)
        print("Cảnh báo: pigpio chưa kết nối (chạy `sudo pigpiod`). Đầu đọc Wiegand bị tắt.")

    # 4. Cảm biến cửa nối thẳng GPIO Pi
    door_sensor = None
    if door_from_gpio:
        def on_gpio_door(is_open):
            on_door(is_open)
            if not is_open:
                arduino_bridge.send_command(ARDUINO_CLOSE_CMD)  # cửa đóng -> Mega khóa lại

        if pi.connected:
            door_sensor = DoorSensorGPIO(
                pi, DOOR_GPIO_PINS, on_door_change=on_gpio_door,
                closed_level=DOOR_CLOSED_LEVEL, debounce_ms=DOOR_DEBOUNCE_MS,
            )
        else:
            print("❌ pigpio chưa kết nối: KHÔNG đọc được cảm biến cửa trên GPIO (chạy `sudo pigpiod`).")

    try:
        root.mainloop()
    except KeyboardInterrupt:
        pass
    finally:
        uhf_listener.stop()
        arduino_bridge.stop()
        if reader:
            reader.cleanup()
        if door_sensor:
            door_sensor.cleanup()
        if door_lamp:
            door_lamp.cleanup()
        if rim_lock:
            rim_lock.cleanup()
        if pi.connected:
            pi.stop()
        print("Đã giải phóng tài nguyên và đóng ứng dụng.")


if __name__ == "__main__":
    main()
