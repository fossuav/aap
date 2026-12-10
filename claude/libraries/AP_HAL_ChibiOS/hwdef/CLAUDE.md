# AI Playbook for ArduPilot ChibiOS Board Porting

<MANDATORY_RULE>
CRITICAL DIRECTIVE: THIS PLAYBOOK MUST BE USED AS THE PRIMARY AND AUTHORITATIVE GUIDE FOR CREATING NEW BOARD DEFINITIONS (HWDEF) AND DOCUMENTATION (README) FOR ARDUPILOT.
</MANDATORY_RULE>

## 1. Goal
To efficiently and accurately create new flight controller board definitions (`hwdef.dat`, `hwdef-bl.dat`) and their corresponding documentation (`README.md`) for the ArduPilot ChibiOS HAL.

## 2. Process Overview
1.  **Gather Information:** Obtain the Betaflight Unified Target configuration file for the board.
2.  **Generate Draft `hwdef`:** Use the conversion script to create a baseline `hwdef.dat`.
3.  **Refine `hwdef`:** Manually verify and clean up the generated definition, ensuring compliance with ArduPilot standards.
4.  **Generate Draft `README`:** Use the `chibios_hwdef.py` tool to generate a skeletal README.
5.  **Refine `README`:** Enhance the documentation with specific board details, images, and configuration instructions.

## 3. Creating `hwdef.dat` and `hwdef-bl.dat`

### 3.1. Automatic Conversion
The primary method for starting a port is to convert a Betaflight configuration file.

*   **Script:** `libraries/AP_HAL_ChibiOS/hwdef/scripts/convert_betaflight_unified.py`
*   **Usage:**
    ```bash
    ./libraries/AP_HAL_ChibiOS/hwdef/scripts/convert_betaflight_unified.py -I <BOARD_ID> <path_to_betaflight_config.conf>
    ```
*   **Outputs:** This will generate `hwdef.dat` and `hwdef-bl.dat` in the current directory.

### 3.2. Manual Refinement (Mandatory)
The auto-generated file is **always** incomplete and requires manual verification.

**Checklist:**
*   **MCU Definition:** Verify `MCU STM32...` matches the actual hardware.
*   **Flash Size:** Ensure `FLASH_SIZE_KB` and `FLASH_RESERVE_START_KB` are correct for the MCU and bootloader.
*   **SPI Table:**
    *   Verify `SPIDEV` entries map to the correct SPI bus and Chip Select (CS) pins.
    *   Ensure IMU, Baro, OSD, and Flash devices are correctly defined.
*   **UART Order:**
    *   `SERIAL_ORDER` determines the mapping to ArduPilot `SERIALx` parameters.
    *   Standard convention: `SERIAL0`=USB, `SERIAL1`=Telem1, `SERIAL2`=Telem2, `SERIAL3`=GPS1, `SERIAL4`=GPS2.
    *   Ensure `OTG1` (USB) is usually `SERIAL0`.
*   **Timers & PWM:**
    *   Betaflight uses different timer allocations. Verify `PWM(...)` assignments.
    *   Group channels sharing the same timer for DShot compatibility.
*   **ADC:**
    *   Verify `BATT_VOLTAGE_SENS`, `BATT_CURRENT_SENS` pins and scales (`HAL_BATT_VOLT_SCALE`, `HAL_BATT_CURR_SCALE`).
    *   Betaflight scales often need conversion.
*   **GPIOs:**
    *   Identify GPIOs for VTX power, Camera switching, etc., and map them to `GPIO(n)` or `RELAY`.
*   **Betaflight settings that do not read the way they look:**
    *   `PINIOn_CONFIG 129` is a push-pull output, inverted: the pin idles **high** while its box is off (`PINIOn_CONFIG 1` idles low). A box named "... OFF" ("12V BEC OFF", "LIGHT OFF") means driving the pin low turns that rail off, so the hwdef pin is `OUTPUT HIGH`, in `hwdef-bl.dat` too. #34844 drove such a pin low and switched its 12V BEC off at boot.
    *   `BEEPER_INVERTED` means the pin goes high to sound, i.e. an active-high buzzer, which is ArduPilot's default (`NTF_BUZZ_ON_LVL` 1). It needs no define.
    *   `USE_BARO_*`, `USE_GYRO_*` and `USE_ACCGYRO_*` list the drivers compiled into the target, not the parts on the board. Probe only what is fitted (§7.4), and ask about an extra `USE_ACCGYRO_*`: it usually marks an alternative IMU population (`USE_ACCGYRO_LSM6DSK320X` is driven by `IMU LSM6DSV`).

### 3.3. Schematic-Driven Generation
When a vendor schematic (PDF or Image) is provided, the AI must perform a structured extraction:

1.  **MCU Pin Tracing:** Systematically list MCU pins (e.g., `PA9`, `PB12`) and their Net Labels.
2.  **Net Matching:**
    *   **Comms:** Match `TX/RX` labels to UARTs. Trace `SCL/SDA` to I2C buses.
    *   **Sensors:** Identify chips connected to SPI/I2C buses (e.g., "ICM42688 on SPI1", "DPS310 on I2C2").
    *   **Actuators:** Trace `M1`, `M2`... to their Timer/Channel pins.
3.  **Peripheral Identification:** Note specific part numbers for IMUs, Barometers, and Regulators to populate `hwdef.dat` comments and README features.
4.  **Connector Mapping:** Correlate physical connectors (e.g., "J1 - GPS") with the traced MCU pins to generate the README "UART Mapping" table.
5.  **DNP/Not Install Components:** Watch for components marked "Not Install", "DNP" (Do Not Populate), or "NC" on the schematic. These have PCB footprints but are not soldered. It is safe to include `COMPASS`, `BARO`, or `IMU` probe lines for these in the hwdef (the probe fails silently), which allows future board revisions to populate them without hwdef changes. Note DNP status in hwdef comments.

### 3.4. Vendor-Provided hwdef Refinement
If a vendor provides a draft `hwdef.dat`, use it as a base but treat it as potentially inaccurate.

1.  **Cross-Verification:** Cross-reference all pin assignments against provided schematics or high-res photos. Vendors often make copy-paste errors from other board definitions.
2.  **Missing Information:** Identify and add missing mandatory defines (e.g., `HAL_STORAGE_SIZE`, `OSCILLATOR_HZ`, `MCU_CLOCKRATE_MHZ`).
3.  **Sanitize Style:** Re-format the file to meet the **Style Guide (Section 11)**. This includes adding section headers and descriptive comments.
4.  **Audit `SERIAL_ORDER`:** **MANDATORY**: Ensure "Natural Order" is followed. Re-order UARTs so `SERIALn` maps to `UARTn`. Use `EMPTY` to skip gaps. Avoid random or vendor-specific ordering.

### 3.5. PWM & Timer Optimization
*   **DShot Priority:** Prioritize bi-directional DShot support for the first 4-8 motor outputs.
*   **H7 flight controllers are expected to offer bi-directional DShot.** A new H7 board should either tag its motor channel pairs `BIDIR` directly, or ship a separate `<Board>-bdshot` target that remaps the timers (§3.6). Boards with no motor outputs - AP_Periph nodes, CAN adapters, carrier and eval boards - are exempt.
*   **Timer Selection:**
    *   Use `TIMx_CH1` through `TIMx_CH4`.
    *   **Avoid** complimentary channels (`TIMx_CH1N`) for DShot motors as they do not support bi-directional communication.
    *   **BIDIR Constraints:**
        *   **TIM12, TIM13 and TIM14 cannot do it at all.** Per the STM32H743 datasheet (DS12110 Rev 8, Table 5 "Timer feature comparison") these are the only PWM-capable timers whose *DMA request generation* column reads **No**. No DMA request means no input capture, so bi-directional DShot is impossible - and plain DShot is too, which is why every in-tree board using TIM12 for PWM marks it `NODMA`. Put motors on TIM1-TIM8 or TIM15.
        *   **TIM15/16/17 *are* capable** - their DMA request generation column reads Yes, and the generator emits a live `HAL_IC15_CHn_DMA_CONFIG` for them (see `AnyleafH7`, which flies BIDIR on `TIM15_CH1`). Do not reject these; the constraint is TIM12/13/14, not "anything above TIM8".
        *   **NEVER** apply `BIDIR` to `TIM4_CH4` (DMA conflict).
        *   `BIDIR` on a complementary channel (`TIMx_CHnN`) is **silently dropped** by the generator - see the `not compl` guard in `chibios_hwdef.py`. It does nothing. Remap the pin to a normal channel instead.
        *   Tag **one channel per pair, not every channel.** Tagging both channels of a CH1/CH2 or CH3/CH4 pair achieves nothing and a reviewer will ask you to remove it.
    *   **BIDIR Tag:** Bi-directional DShot works with timer channel **pairs**: CH1/CH2 and CH3/CH4. Apply `BIDIR` to one channel in **each pair** that uses bi-directional DShot.
        *   If using CH1-CH4 on a timer (4 motors), you need BIDIR on **both** pairs: one on CH1 or CH2, AND one on CH3 or CH4.
        *   *Example (4 motors on TIM1):*
            ```
            PE9  TIM1_CH1 TIM1 PWM(1) GPIO(50) BIDIR  # Enables BIDIR for CH1/CH2 pair
            PE11 TIM1_CH2 TIM1 PWM(2) GPIO(51)
            PE13 TIM1_CH3 TIM1 PWM(3) GPIO(52) BIDIR  # Enables BIDIR for CH3/CH4 pair
            PE14 TIM1_CH4 TIM1 PWM(4) GPIO(53)
            ```
        *   *Note:* On F4/F7, the channel with the `BIDIR` tag determines which DMA channel is used for input capture. On H7, it is less critical but still good practice.
*   **Alternative Mappings:** If the default assignment is a complimentary channel (e.g., `TIM1_CH1N`), check the MCU definition script (e.g., `libraries/AP_HAL_ChibiOS/hwdef/scripts/STM32H743xx.py`) for alternative functions (e.g., `TIM3_CH2`) on the same pin that support DShot.

### 3.6. `-bdshot` Variant Targets

When the base board's motor pins land on timers that cannot do bi-directional DShot (commonly complementary channels, or a timer already taken by the system tick or the buzzer), ship a second target rather than compromising the standard one. The variant inherits everything and overrides only the motor block:

```bash
# libraries/AP_HAL_ChibiOS/hwdef/<Board>-bdshot/hwdef.dat
include ../<Board>/hwdef.dat

USE_BOOTLOADER_FROM_BOARD <Board>

# undefine every pin being remapped before redefining it
undef PC7 PC6 PB0 PB1 PA0 PA1 PA15

# ... remapped motor outputs, one BIDIR per channel pair ...

DMA_PRIORITY SPI1* SPI4*
DMA_NOSHARE SPI1* SPI4* TIM3* TIM2* TIM5* TIM4*
```

A variant target does **not** need its own `hwdef-bl.dat`, bootloader binaries, `APJ_BOARD_ID`, or `README.md`:

*   `USE_BOOTLOADER_FROM_BOARD` makes it reuse the parent's bootloader. This is preferred over duplicating a byte-identical `_bl.bin`/`_bl.hex` pair into `Tools/bootloaders/`, which some older boards do.
*   The board ID is inherited from the parent, and **must** be shared - that is what lets the same bootloader flash both targets. A separate ID would be the bug.
*   32 of the 35 `-bdshot` targets in tree ship no README; a short one pointing back at the parent and describing the differences (which outputs gained BIDIR, what the buzzer does now) is welcome but not required.

Reviewers: do not report these as missing files. See §13.4 for the `DMA_NOSHARE` reasoning.

## 4. Creating `README.md`

### 4.1. AI-Driven Generation (Preferred)
Do **not** use the `chibios_hwdef.py --generate-readme` script, as it is error-prone. Instead, generate the README directly by analyzing the `hwdef.dat` file and applying the logic below.

### 4.2. Complete Feature Extraction Checklist (MANDATORY)
**CRITICAL:** The README must document ALL features present in the `hwdef.dat`. Use this checklist to ensure nothing is missed:

#### 4.2.1. Battery Monitoring
*   `HAL_BATT_MONITOR_DEFAULT` -> `BATT_MONITOR`
*   `HAL_BATT_VOLT_PIN` -> `BATT_VOLT_PIN`
*   `HAL_BATT_CURR_PIN` -> `BATT_CURR_PIN`
*   `HAL_BATT_VOLT_SCALE` -> `BATT_VOLT_MULT`
*   `HAL_BATT_CURR_SCALE` -> `BATT_AMP_PERVLT` (Note the name change!)
*   **Second Battery:** If `HAL_BATT2_VOLT_PIN` or `HAL_BATT2_CURR_PIN` exist, document them in a separate subsection.

#### 4.2.2. Analog Inputs (Often Missed!)
*   **RSSI:** If `RSSI_ADC` or `BOARD_RSSI_ANA_PIN` is defined, add an "Analog RSSI and AIRSPEED inputs" section.
*   **Airspeed:** If `PRESSURE_SENS` or `HAL_DEFAULT_AIRSPEED_PIN` is defined, document it.

**Determining Analog Pin Numbers (MANDATORY):**
The actual pin numbers used in ArduPilot parameters (e.g., `RSSI_PIN`, `ARSPD_PIN`) are NOT the MCU pin names. They are assigned during build. To find them:

1.  Run `./waf configure --board <BoardName>`
2.  Look at `build/<BoardName>/hwdef.h` for `HAL_ANALOG_PINS`:
    ```c
    #define HAL_ANALOG_PINS \
    {  4,  4,  2*3.30/4096 }, /* PC4 PRESSURE_SENS */ \
    {  7,  7,    3.30/4096 }, /* PA7 BATT2_CURRENT_SENS */ \
    {  8,  8,    3.30/4096 }, /* PC5 RSSI_ADC */ \
    { 10, 10,    3.30/4096 }, /* PC0 BATT_VOLTAGE_SENS */ \
    { 11, 11,    3.30/4096 }, /* PC1 BATT_CURRENT_SENS */ \
    { 18, 18,    3.30/4096 }, /* PA4 BATT2_VOLTAGE_SENS */ \
    ```
3.  The first number in each entry is the ArduPilot pin number. Map them:
    *   `PRESSURE_SENS` -> `ARSPD_PIN` (e.g., 4)
    *   `RSSI_ADC` -> `RSSI_PIN` (e.g., 8)
    *   `BATT_VOLTAGE_SENS` -> `BATT_VOLT_PIN` (e.g., 10)
    *   `BATT_CURRENT_SENS` -> `BATT_CURR_PIN` (e.g., 11)
    *   `BATT2_VOLTAGE_SENS` -> `BATT2_VOLT_PIN` (e.g., 18)
    *   `BATT2_CURRENT_SENS` -> `BATT2_CURR_PIN` (e.g., 7)

*   Example section:
    ```markdown
    ## Analog RSSI and AIRSPEED inputs

    Analog RSSI uses RSSI_PIN 8
    Analog Airspeed sensor would use ARSPD_PIN 4
    ```

#### 4.2.3. PWM/Motors
*   Analyze `PWM(n)` entries.
*   Group channels sharing the same timer (e.g., `TIM3_CH1`, `TIM3_CH2`).
*   If `BIDIR` is present, note that those channels support bi-directional DShot.
*   Document LED strip output if present (usually `TIM1_CH1` with `# for WS2812 LED` comment).

#### 4.2.4. Sensors (Features List)
*   **Baro:** Look for `BARO` lines (e.g., `BARO DPS310`).
*   **Compass:** Look for `COMPASS` lines. If absent, assume "No builtin compass" unless `HAL_PROBE_EXTERNAL_I2C_COMPASSES` is defined.
*   **IMU:** Look for `IMU` lines (e.g., `ICM42688`). Note if dual IMUs exist.

#### 4.2.5. OSD
*   Check for `define OSD_ENABLED 1` and `SPIDEV osd ...` or `SPIDEV icm42688...`.
*   Note the OSD chip (MAX7456/AT7456E - they are compatible).

#### 4.2.6. CAN Bus (Often Missed!)
*   If `CAN1_RX`/`CAN1_TX` are defined, add a "CAN" section to the README.
*   Note if there's a silent pin (`GPIO_CAN1_SILENT`).
*   Example:
    ```markdown
    ## CAN

    The board has a CAN port for DroneCAN peripherals. CAN is active by default.
    ```

#### 4.2.7. GPIOs and Relays
*   Look for `PINIO1`, `PINIO2`, `VTX_PWR`, `CAM_SW` lines.
*   Map these to their `GPIO(n)` number.
*   Document the default state (HIGH/LOW) and function.
*   If `RELAYn_PIN_DEFAULT` is defined, mention which RELAY controls it.

#### 4.2.8. defaults.parm (Minimal Use)
**IMPORTANT:** Board definitions should NOT set user preferences in `defaults.parm`. Most parameters should be left for users to configure.

**Allowed in defaults.parm:**
*   `SERVO13_FUNCTION 120` - NeoPixel LED output (if board has dedicated LED pad)
*   **Motor frame type on flight-stack copter boards:** small FPV / "BetaflightX"-style copter boards typically ship with their ESCs wired in the Betaflight motor order, so setting the frame type to match (`FRAME_TYPE 12` via `defaults.parm`, or `define HAL_FRAME_TYPE_DEFAULT 12` in `hwdef.dat`) is accepted practice — users would otherwise have to remap motors before the first arm. This is the one frame-related setting boards may bake in. `FRAME_CLASS` is still left to the user.

**NOT allowed in defaults.parm:**
*   `MOT_PWM_TYPE` - User chooses DShot/PWM type
*   `SERVO_DSHOT_ESC` - User chooses ESC protocol
*   `FRAME_CLASS` - User chooses frame type
*   `NTF_LED_LEN` - User configures LED count
*   `RC_OPTIONS`, `FLTMODE_CH`, `RC*_REVERSED` - User preferences
*   Any flight behavior parameters

### 4.3. Refinement and Formatting
You **must** manually enhance the generated content to match the high-quality standards of existing boards (e.g., `TBS_LUCID_H7`, `TBS_LUCID_H7_WING_AIO`). The README should be "full" and meaningful, not just a bare list of pins.

**Standard Structure:**
1.  **Title:** `<Board Name> Flight Controller`
2.  **Introduction:** Brief description and **link to the manufacturer's product page**.
    *   If no manufacturer link is available, use a placeholder: `produced by [Manufacturer Name](URL_HERE)` and note it needs to be filled in.
3.  **Features (Detailed):** Bulleted list of specs. Include:
    *   **MCU:** Type, Speed (MHz), Flash size.
    *   **Sensors:** Specific IMU types (e.g., "Dual ICM42688"), Barometer type.
    *   **Power:** Input voltage range (e.g., "2S-6S"), BEC ratings (Volts/Amps).
    *   **Interfaces:** UART count, PWM count, I2C/CAN/USB support.
    *   **Mechanical:** Mounting holes, dimensions (if known).
4.  **Pinout:** Include images (Top, Bottom, etc.). Use `![Alt Text](Image.png "Title")`. Mention connector types (e.g., "JST-GH").
    *   **CRITICAL - Image Verification:** Before referencing image files, **verify they exist** in the board directory. Do NOT include `![image](Top.png)` references if the files don't exist.
    *   If no images are available, either:
        *   Omit the Pinout section entirely, OR
        *   Add a placeholder: `*Pinout images not yet available.*`
    *   Common image files: `Top.png`, `Bottom.png`, `Pinout.png`, `<BoardName>.png`
5.  **UART Mapping:** Table/List mapping `SERIALx` to physical UARTs and functions.
    *   **Do NOT** list `EMPTY` or missing UARTs in the README.
    *   Include the default protocol from `DEFAULT_SERIALn_PROTOCOL` (e.g., "MAVLink2", "GPS", "RC Input").
    *   Note DMA capabilities if relevant (check `NODMA` in hwdef).
    *   Note physical location if known (e.g., "RX1 in HD VTX connector", "on ESC connector").
    *   Include flow control info if UART has CTS/RTS pins defined.
6.  **RC Input:** Explain how to connect RC (SBUS, CRSF, etc.) and any necessary parameters.
7.  **OSD Support:** Mention Analog (MAX7456) and Digital (DisplayPort/MSP) support.
8.  **PWM Output:** Detail channel groups and DShot compatibility.
    *   Mention specific physical locations if relevant (e.g., "M1-M4 on 4-in-1 connector").
    *   Note default functions (e.g., "PWM 13 is Serial LED by default").
9.  **Battery Monitoring:** **CRITICAL**. List exact parameter settings:
    *   `:ref:BATT_MONITOR<BATT_MONITOR>`
    *   `:ref:BATT_VOLT_PIN<BATT_VOLT_PIN__AP_BattMonitor_Analog>`, `:ref:BATT_CURR_PIN<BATT_CURR_PIN__AP_BattMonitor_Analog>`
    *   `:ref:BATT_VOLT_MULT<BATT_VOLT_MULT__AP_BattMonitor_Analog>`, `:ref:BATT_AMP_PERVLT<BATT_AMP_PERVLT__AP_BattMonitor_Analog>`
    *   **If second battery pads exist** (check for `HAL_BATT2_VOLT_PIN`), add a subsection:
        ```markdown
        Pads for a second analog battery monitor are provided. To use:

        - Set BATT2_MONITOR 4
        - BATT2_VOLT_PIN 18
        - BATT2_CURR_PIN 7
        - BATT2_VOLT_MULT 11.0
        - BATT2_AMP_PERVLT as required
        ```
10. **Analog RSSI and Airspeed:** If defined in hwdef, document the pin numbers.
11. **CAN:** If CAN port exists, document it (even briefly).
12. **Compass:** State if internal exists or if external is required (I2C).
13. **GPIO/Relay Control:** Document VTX power, camera switch, or other user-controllable GPIOs with their default states and RELAY assignments.
14. **Loading Firmware:** Standard blurb about DFU and `apj` loading.

## 5. Examples

**Reference Commit:** `a3262271` (TBS Lucid H7 Wing AIO)
**Reference READMEs:**
*   `libraries/AP_HAL_ChibiOS/hwdef/TBS_LUCID_H7/README.md`
*   `libraries/AP_HAL_ChibiOS/hwdef/TBS_LUCID_H7_WING_AIO/README.md`

## 6. Verification and Completion

### 6.1. Board ID Registration (MANDATORY for new boards)
Every new board requires a unique `APJ_BOARD_ID`. This ID is used by the bootloader and ground stations.

**Process:**
1.  **Check existing IDs:** Review `Tools/AP_Bootloader/board_types.txt` for existing entries.
2.  **Find an available ID:**
    *   Look for gaps in existing ranges (IDs 1000-7199 for regular boards).
    *   Do NOT use IDs above 7199 for regular boards.
    *   IDs 10000+ are reserved for OpenDroneID variants (base_id + 10000).
3.  **Add your board ID:**
    ```
    AP_HW_<BoardName>                    <unique_id>
    ```
4.  **Verify no duplicates:**
    ```bash
    grep <your_id> Tools/AP_Bootloader/board_types.txt
    ```

**Example gaps to fill:** Check ranges like 1213-1221, 1224-1226, etc.

**In hwdef.dat:** Reference the board ID:
```
APJ_BOARD_ID AP_HW_<BoardName>
```

### 6.2. Build Verification
Before finalizing:
*   Run `./waf configure --board <BoardName>` to ensure `hwdef.dat` parses correctly.
*   Run `./waf copter` (or appropriate vehicle) to ensure it compiles.
*   Check the README rendering to ensure images and tables look correct.

### 6.3. README Completeness Checklist
**MANDATORY:** Before considering the README complete, verify ALL of these items:

| Feature | hwdef.dat Pattern | README Section Required? |
|---------|-------------------|--------------------------|
| Second Battery | `HAL_BATT2_VOLT_PIN` | Yes - add BATT2 subsection |
| Analog RSSI | `RSSI_ADC` or `BOARD_RSSI_ANA_PIN` | Yes - "Analog RSSI and AIRSPEED" |
| Analog Airspeed | `PRESSURE_SENS` or `HAL_DEFAULT_AIRSPEED_PIN` | Yes - "Analog RSSI and AIRSPEED" |
| CAN Port | `CAN1_RX`/`CAN1_TX` | Yes - "CAN" section |
| VTX Power GPIO | `PINIO1` with `VTX` comment or `GPIO(81)` | Yes - "VTX Power Control" |
| Camera Switch | `CAM_SW` or `PINIO` with camera comment | Yes - "Camera Control" |
| LED Strip | `PWM(13)` with LED comment, `SERVO13_FUNCTION 120` | Yes - mention in PWM Output |
| Flow Control | `UARTx_CTS`/`UARTx_RTS` pins | Yes - note in UART Mapping |
| Pinout Images | Files exist in board directory | Only if files exist! |

### 6.4. Cross-Reference Verification
Ensure consistency between `hwdef.dat` and `README.md`:
*   OSD chip name matches (MAX7456/AT7456E are compatible)
*   UART count matches `SERIAL_ORDER` (excluding EMPTY entries)
*   PWM count matches number of `PWM(n)` entries
*   IMU names match `IMU` lines exactly
*   Battery scale values match `HAL_BATT_VOLT_SCALE` and `HAL_BATT_CURR_SCALE`
*   **Serial protocol defaults:** If README says a port is for RC Input, GPS, etc., the corresponding `DEFAULT_SERIALn_PROTOCOL` must be set in hwdef (e.g., `SerialProtocol_RCIN`, `SerialProtocol_GPS`)

### 6.5. Bootloader Build (MANDATORY for new boards)
**Every new board MUST have bootloader binaries built and committed.**

**hwdef-bl.dat Required Elements:**
The bootloader hwdef must include these mandatory defines (often inherited from main hwdef via `include`):
*   `FLASH_SIZE_KB` - Total flash size (e.g., 2048 for H7)
*   `STM32_ST_USE_TIMER` - Must match main hwdef, must be 32-bit timer
*   Crystal/oscillator defines if not using defaults

**SD Card Flash Support (recommended for boards with SD card):**
If the board has an SD card, add support for flashing firmware from SD card in the bootloader:
```
# ChibiOS config for FATFS
define CH_CFG_USE_MEMCORE 1
define CH_CFG_USE_HEAP 1
define CH_CFG_USE_SEMAPHORES 0
define CH_CFG_USE_MUTEXES 1
define CH_CFG_USE_DYNAMIC 1
define CH_CFG_USE_WAITEXIT 1
define CH_CFG_USE_REGISTRY 1

# SDMMC pins (copy from main hwdef)
PB14 SDMMC2_D0 SDMMC2
# ... other SDMMC pins ...

define FATFS_HAL_DEVICE SDCD2  # or SDCD1 for SDMMC1
define HAL_OS_FATFS_IO 1
define AP_BOOTLOADER_FLASH_FROM_SD_ENABLED 1
```
See `hwdef/Aeromind6X/hwdef-bl.dat` for a complete example.

```bash
# Build the bootloader
python3 Tools/scripts/build_bootloaders.py <BoardName>
```

**Output files (all three are created):**
*   `Tools/bootloaders/<BoardName>_bl.bin` - Binary file (MUST be committed)
*   `Tools/bootloaders/<BoardName>_bl.hex` - Hex file (MUST be committed)
*   `Tools/bootloaders/<BoardName>_bl.elf` - ELF file (do NOT commit)

**Verify the bootloader was created:**
```bash
ls -la Tools/bootloaders/<BoardName>_bl.*
```

The bootloader binary is embedded in the main firmware build, so this step must be completed before the board can be used by others.

### 6.6. Commit and Pull Request Creation
When submitting a new board definition:

**Required files for PR (all must be committed):**
1.  `libraries/AP_HAL_ChibiOS/hwdef/<BoardName>/hwdef.dat` - Main hardware definition
2.  `libraries/AP_HAL_ChibiOS/hwdef/<BoardName>/hwdef-bl.dat` - Bootloader hardware definition
3.  `libraries/AP_HAL_ChibiOS/hwdef/<BoardName>/README.md` - Documentation
4.  `libraries/AP_HAL_ChibiOS/hwdef/<BoardName>/defaults.parm` - Default parameters (if needed)
5.  `Tools/AP_Bootloader/board_types.txt` - Add new unique board ID
6.  `Tools/bootloaders/<BoardName>_bl.bin` - Bootloader binary
7.  `Tools/bootloaders/<BoardName>_bl.hex` - Bootloader hex file

**Complete workflow:**
```bash
# 1. Verify board ID is unique
grep <your_id> Tools/AP_Bootloader/board_types.txt

# 2. Configure and build to verify hwdef.dat
./waf configure --board <BoardName>
./waf copter

# 3. Build bootloader (MANDATORY)
python3 Tools/scripts/build_bootloaders.py <BoardName>

# 4. Verify bootloader files exist
ls Tools/bootloaders/<BoardName>_bl.bin Tools/bootloaders/<BoardName>_bl.hex

# 5. Create commits (one per subsystem)
# Commit 1: Board ID
git add Tools/AP_Bootloader/board_types.txt
git commit -m "AP_Bootloader: add <BoardName> board ID"

# Commit 2: Bootloader binaries
git add Tools/bootloaders/<BoardName>_bl.bin Tools/bootloaders/<BoardName>_bl.hex
git commit -m "bootloaders: add <BoardName>"

# Commit 3: hwdef files
git add libraries/AP_HAL_ChibiOS/hwdef/<BoardName>/
git commit -m "hwdef: add <BoardName> board support"
```

**Commit structure (MANDATORY - one commit per subsystem):**
ArduPilot requires separate commits for each subsystem. The commit message prefix must match the subdirectory name:

| Files | Subdirectory | Commit Prefix |
|-------|--------------|---------------|
| `Tools/AP_Bootloader/board_types.txt` | `AP_Bootloader` | `AP_Bootloader:` |
| `Tools/bootloaders/<BoardName>_bl.*` | `bootloaders` | `bootloaders:` |
| `libraries/AP_HAL_ChibiOS/hwdef/<BoardName>/` | `hwdef` | `hwdef:` |

**Example commits for a board named "FooFC":**
1. `AP_Bootloader: add FooFC board ID`
2. `bootloaders: add FooFC`
3. `hwdef: add FooFC board support`

**PR Description should include:**
*   Board manufacturer and product page link
*   Key features (MCU, IMUs, interfaces)
*   Any special notes about the board
*   Confirmation that it builds successfully

## 7. Best Practices & Reference

### 7.1. Header & ID
*   **Header:** Always start with `# hw definition file for processing by chibios_hwdef.py` and `# for <Board Name> hardware`.
*   **Board ID:** Use `APJ_BOARD_ID AP_HW_<BoardName>`.

### 7.2. MCU & System
*   **H7:** `MCU STM32H7xx STM32H743xx`, `FLASH_RESERVE_START_KB 128`.
    *   **Storage goes with the reserve.** On 128 KB-sector H7s, pair `FLASH_RESERVE_START_KB 128` with `STORAGE_FLASH_PAGE 14` (storage in the last two sectors), or `FLASH_RESERVE_START_KB 384` with `STORAGE_FLASH_PAGE 1` (storage in sectors 1-2). Never 384 with page 14: sectors 1-2 then sit unused and the app loses 256 KB, and the bootloader built from it takes `FLASH_RESERVE_END_KB` from the storage page and refuses the larger firmware. Get it right before release; moving storage later wipes users' parameters.
*   **F7:** `MCU STM32F7xx STM32F745xx`, `FLASH_RESERVE_START_KB 96`.
*   **F4:** `MCU STM32F4xx STM32F405xx`, `FLASH_RESERVE_START_KB 48`.

**System Timer (`STM32_ST_USE_TIMER`):**

*   **Default if not set in hwdef:** comes from `libraries/AP_HAL_ChibiOS/hwdef/common/stm32*_mcuconf.h`.
    *   **F1/F3/F4/F7/G4/L4/L4+: TIM2** (this is what gets used unless you override).
    *   **H7 (all variants — base, A3, type2): TIM5.**
*   **32-bit timers (TIM2/TIM5) are preferred** because they don't need extra config and don't suffer wrap-around quirks.
*   **16-bit timers (TIM3, TIM4, TIM12, TIM13, TIM14, etc.) are valid** as long as you also set `define CH_CFG_ST_RESOLUTION 16` — ChibiOS then runs the tick in 16-bit mode. Without that define a 16-bit timer will misbehave; with it, boards that need to free both TIM2 and TIM5 for PWM can fall back to TIM3/TIM4 cleanly.
*   **Only override when you have to.** Override when the default timer is also used for PWM (or another peripheral), since the same hardware timer cannot serve both jobs.
    *   F7 board uses TIM2 for PWM? → set `STM32_ST_USE_TIMER 5`.
    *   F7 board uses TIM5 for PWM (TIM2 free)? → no override needed; leave the default.
    *   F4 board uses both TIM2 and TIM5 for PWM? → set `STM32_ST_USE_TIMER 4` plus `define CH_CFG_ST_RESOLUTION 16` (or any free 16-bit timer).
    *   H7 board uses TIM5 for PWM? → set `STM32_ST_USE_TIMER 2`.
    *   H7 board uses TIM2 for PWM (TIM5 free)? → no override needed.
*   **The bootloader does not need the override.** It runs no PWM, so `hwdef-bl.dat` normally omits `STM32_ST_USE_TIMER` entirely - 176 boards in tree set it in `hwdef.dat` alone, against a single board where the two files disagree. Only when `hwdef-bl.dat` *also* sets it must the values match. A missing bootloader override is not a defect; a *different* one is.
*   **Clock:** Explicitly set `MCU_CLOCKRATE_MHZ` (e.g., 480 for H7).
*   **LEDs:** If using standard notifications + external/onboard LEDs, ensure `define DEFAULT_NTF_LED_TYPES 455` is set if needed (sets bits 0,1,2,6,7,8).

### 7.3. Peripherals
*   **UARTs — two valid conventions for `SERIAL_ORDER`:**
    *   `SERIAL0` is always `OTG1` (USB) under both conventions.
    *   **UART-numbered convention** (most non-Pixhawk boards). `SERIAL1 → UART1`, `SERIAL2 → UART2`, … Use `EMPTY` to skip missing instances (e.g. if `UART5` is missing: `SERIAL_ORDER OTG1 USART1 USART2 USART3 UART4 EMPTY USART6`). Use this when the board's silkscreen/README labels ports as `TX1/RX1`, `TX3/RX3`, etc. — the user expects `SERIALn` to match the printed number.
    *   **Pixhawk-family convention.** `SERIALn` index follows the *physical port label* on the board (`TELEM1`, `TELEM2`, `GPS1`, `FrSky`, etc.), not the underlying UART. The remapping is intentional and is the established pattern across Pixhawk6X, CubeOrange, fmuv5, and similar designs (e.g. `SERIAL_ORDER OTG1 UART7 UART5 USART1 UART8 USART2 UART4 USART3 OTG2`). Use this when the README labels ports by function ("Telem1", "GPS", "FrSky") rather than by UART number.
    *   **The convention must match the README.** The failure mode this rule prevents is mixing the two — e.g. labelling a port "TX3" in the README while it's actually USART2, or using natural ordering while the silkscreen says "TELEM1/TELEM2/GPS". If the README uses Pixhawk-style port names, a non-natural `SERIAL_ORDER` is correct and expected; do not "fix" it.
    *   **`DEFAULT_SERIALn_PROTOCOL` — only set it when the desired protocol differs from the in-code default for that index.** `libraries/AP_SerialManager/AP_SerialManager.cpp` already supplies defaults: `SERIAL0/1/2 → MAVLink2`, `SERIAL3/4 → GPS`, `SERIAL5+ → None`. A board that wants `SERIAL1 = MAVLink2` (Telem1) and `SERIAL3 = GPS` should **not** set those — they're already correct. Conversely, if the README labels `SERIAL4` as "FrSky" or `SERIAL1` as "GPS2", you **must** set the matching `define DEFAULT_SERIAL4_PROTOCOL …` / `DEFAULT_SERIAL1_PROTOCOL …` so the board ships in the documented state. *Reviewers: don't blanket-flag a missing `DEFAULT_SERIALn_PROTOCOL`; only flag entries where the README's claimed role contradicts the in-code default.*
    *   **Count `n` from `SERIAL_ORDER`, not from the UART number.** Under a non-natural order the two differ, and a define for a SERIALn past the end of the order, or on an `EMPTY` slot, sets nothing. #34844 put `DEFAULT_SERIAL7_PROTOCOL` under its UART7 comment, where SERIAL7 was UART8, and set `DEFAULT_SERIAL8_PROTOCOL` on a board whose order stopped at SERIAL7.
    *   Use `NODMA` for low-bandwidth ports (e.g., GPS, generic UARTs) if DMA channels are scarce.
    *   **RC Input:** Typically `SerialProtocol_RCIN`.
    *   **ESC Telemetry:** `SerialProtocol_ESCTelemetry`.
    *   **Flow Control Verification:** When CTS/RTS pins are assigned, verify they belong to the same UART peripheral as the TX/RX pins. Each UART has specific CTS/RTS pins - check the MCU datasheet alternate function table. Mismatched CTS/RTS pins will not function.
*   **SPI:**
    *   Define `SPIDEV` for all devices.
    *   Use `CS` keyword for Chip Select pins.
    *   **CS/DRDY Pin Naming:** Do NOT use `SPIx_` or `I2Cx_` prefixes for CS or DRDY pin labels (e.g., avoid `SPI1_CS1`, `SPI2_DRDY1`). The hwdef parser interprets these as peripheral alternate function lookups and will fail. Use descriptive names instead: `IMU1_CS`, `IMU2_DRDY`, `BARO_CS`, `OSD1_CS`, `FRAM_CS`, etc.
    *   **SPI Clock Speeds for IMUs:** On H7 MCUs, ICM4xxxx series IMUs (ICM42688, ICM45686, etc.) should use `16*MHZ` as the high clock speed. The actual SPI clock will round to 24 MHz due to H7 clock dividers, which is within the ICM4xxxx rated maximum. Use `2*MHZ` for the low (probe) clock.
        *   Example: `SPIDEV icm45686 SPI1 DEVID1 IMU1_CS MODE3 2*MHZ 16*MHZ`
    *   Example: `SPIDEV osd SPI2 DEVID1 OSD1_CS MODE0 10*MHZ 10*MHZ`.
    *   **SPI6 on STM32H7:** SPI6 uses BDMA (not regular DMA), so it does not consume regular DMA channels. It is safe to enable SPI6 even when DMA channels are scarce. Do not disable SPI6 to "save DMA channels" - that reasoning only applies to SPI1-SPI5.
*   **I2C:**
    *   Order matters: `I2C_ORDER I2C2 I2C1`.
    *   Internal barometers often on a specific bus.
    *   **HAL_I2C_INTERNAL_MASK:** This bitmask identifies which I2C buses are internal (not user-accessible). The bit position corresponds to the bus **index in I2C_ORDER** (not the I2C peripheral number).
        *   *Example:* If `I2C_ORDER I2C1 I2C2 I2C4` and I2C1 has internal sensors only:
            *   I2C1 = bus index 0 → bit 0 = 1
            *   I2C2 = bus index 1 → bit 1 = 0 (external)
            *   I2C4 = bus index 2 → bit 2 = 0 (external)
            *   `define HAL_I2C_INTERNAL_MASK 1` (0b001)
        *   If both I2C1 and I2C4 are internal: `define HAL_I2C_INTERNAL_MASK 5` (0b101)
    *   **Pull-ups — check the schematic, do not assume.** I2C pins are generated as `OPENDRAIN` with **no internal pull** (`FLOATING`) unless the pin line carries `PULLUP`. An I2C bus with no pull-ups anywhere does not work at all.
        *   Almost all boards fit external pull-ups (typically 2.2k-4.7k to 3.3V) on every SDA/SCL pair. When they do, leave the pin lines bare: `PB6 I2C1_SCL I2C1`. Adding `PULLUP` there parallels the STM32's ~40k internal with the external resistor, shifting the effective value by ~10% and falsely implying the board depends on the internal pull.
        *   Only when a bus genuinely has no external resistors, add `PULLUP` to **both** its lines: `PB6 I2C1_SCL I2C1 PULLUP` / `PB7 I2C1_SDA I2C1 PULLUP`. Around 30 in-tree boards do this. Treat it as a fallback, not a fix: ~40k is far too weak for reliable 400kHz operation, so tell the vendor to fit resistors.
        *   Check **every** bus in `I2C_ORDER`, internal ones included — a board can populate pull-ups on its external connectors and omit them on an internal sensor bus.
        *   Without a schematic you cannot tell the two cases apart, because both look like a bare pin line. Ask rather than guess.
*   **ADC:**
    *   Use `ADC1` for battery.
    *   Standard scaling: `SCALE(1)`.
    *   Define `HAL_BATT_VOLT_PIN`, `HAL_BATT_CURR_PIN`, `HAL_BATT_VOLT_SCALE` (e.g., 11.0), `HAL_BATT_CURR_SCALE`.
    *   **Resolve the pin against `ADC1_map`/`ADC2_map`/`ADC3_map` in `scripts/STM32<MCU>xx.py`, not against the schematic's net label.** Those dicts are what the generator uses: a pin missing from `ADC3_map` cannot be written as `ADC3` at all, and a vendor labelling a pin `ADC3_INP0` is naming one function, not the only one. Prefer `ADC1` — it covers the most pins on every package. See §12.5 for the `PC2`/`PC3` `_C`-pad case on H7, which is routinely and wrongly written off as unusable on 100-pin parts.
*   **PWM/Motors:**
    *   Use `BIDIR` for DShot capability.
    *   Group timers carefully (comments like `# Motors` vs `# LEDs` help).
    *   **`NODMA` on PWM pins:** a timer keeps its UP DMA unless *every* PWM pin on it is `NODMA`, and both DShot and LED strips need that DMA; without it the group falls back to PWM ("failed, no DMA" in `RCOutput.cpp`). So `NODMA` suits servo-only timers, never an LED strip or a motor timer. When an LED or motor timer is left without a stream (`can't be resolved for DMA` in `hwdef.h`), free one with `NODMA` on slow UARTs instead.
    *   **PWM-only outputs:** If a timer is used as the system timer (e.g., TIM2 or TIM5 via `STM32_ST_USE_TIMER`), its PWM outputs cannot use DShot and should be marked `NODMA` to free DMA channels for other peripherals.

### 7.4. Sensors
*   **Baro:** `BARO DPS310 I2C:0:0x76` (Driver Bus:Instance:Addr).
    *   List the part that is fitted, not every driver the Betaflight target compiles. Probing several drivers at both addresses can hand the chip to the wrong one: the DPS310 driver (`AP_Baro_DPS280`) accepts product ID 0x10, which is also the SPL06-001's chip ID, so an SPL06 needs its own `BARO SPL06 ...` line.
    *   The DPS310 driver's enable define is `AP_BARO_DPS280_ENABLED`; `AP_BARO_DPS310_ENABLED` does not exist.
*   **Compass:**
    *   If none internal: `define ALLOW_ARM_NO_COMPASS`, `define AP_COMPASS_PROBING_ENABLED 1`.
    *   `define HAL_I2C_INTERNAL_MASK 0`.
    *   **Deprecated defines (do NOT use):**
        *   `HAL_PROBE_EXTERNAL_I2C_COMPASSES` → use `AP_COMPASS_PROBING_ENABLED 1` instead.
        *   `HAL_COMPASS_DISABLE_IST8310_INTERNAL_PROBE` → use `AP_COMPASS_IST8310_INTERNAL_BUS_PROBING_ENABLED 0` instead. This only stops the generic probe sweep (`AP_COMPASS_PROBING_ENABLED`, `Compass::_probe_external_i2c_compasses()`) from trying the IST8310 addresses on internal buses. Explicit `COMPASS IST8310 ...` lines go through `HAL_MAG_PROBE_LIST` and are probed regardless, so a board that declares its internal IST8310 with a `COMPASS` line and sets this to 0 is correct: the sweep leaves that chip alone instead of claiming it first with the sweep's default rotation. Reviewers: do not report such a board as having no internal compass.
        *   `HAL_COMPASS_DISABLE_RM3100_INTERNAL_PROBE` → use `AP_COMPASS_RM3100_INTERNAL_BUS_PROBING_ENABLED 0` instead. Same scope as the IST8310 flag: it gates only the generic sweep on internal buses, never an explicit `COMPASS RM3100 ...` line.
    *   **The sweep runs before the `COMPASS` lines and can take the onboard chip.** `Compass::_detect_backends()` runs the generic sweep (`_probe_external_i2c_compasses()`) before `HAL_MAG_PROBE_LIST`, the sweep probes with `ROTATION_NONE`, and a later probe of a bus and address already registered is skipped. So with `AP_COMPASS_PROBING_ENABLED 1`, an onboard compass the sweep covers is registered with the sweep's rotation and external flag, and its `COMPASS` line never applies. Stop the sweep for that chip on that kind of bus: `AP_COMPASS_<CHIP>_INTERNAL_BUS_PROBING_ENABLED 0` on a bus in `HAL_I2C_INTERNAL_MASK`, `AP_COMPASS_<CHIP>_EXTERNAL_BUS_PROBING_ENABLED 0` on a bus outside it. The external one also stops the sweep finding that chip on any other external bus, so an external module with the same chip then needs its own `COMPASS` line. Only some chips have these defines (see `AP_Compass_config.h`), and moving the bus into or out of the mask does not escape the sweep, since the internal-bus sweep is on whenever probing is. Calibration hides the fault on a compass flagged external: `COMPASS_AUTO_ROT` defaults to 2, which corrects an external compass's orientation, so a calibrated unit shows `COMPASS_ORIENT` set to the intended rotation instead of 0. Reviewers: for a board with probing on and a `COMPASS` line, find that chip's loop in `_probe_external_i2c_compasses()` and check which buses it walks. 3DRControlN1 (#33427) declared its AK09940A on I2C1 with `ROTATION_YAW_180` under `HAL_I2C_INTERNAL_MASK 0`, and the sweep took it with `ROTATION_NONE`.
*   **IMU:**
    *   `IMU <Driver> SPI:<name> <Rotation>`
    *   Example: `IMU Invensensev3 SPI:imu1 ROTATION_YAW_270`.
    *   **High-resolution sampling (`HAL_INS_HIGHRES_SAMPLE`):** several Invensensev3 parts can return extra FIFO resolution, and a board with one should normally enable it. Capable chips (see the switch in `AP_InertialSensor_Invensensev3.cpp`): **ICM42688, IIM42652, IIM42653** (19-bit) and **ICM45686, ICM56686** (20-bit). ICM40609/ICM42605/ICM40605 have no hi-res FIFO; ICM42670 has one but the driver marks it "not working" and skips it.
        *   **SPI only.** The driver sets `highres_sampling` only when the device is on SPI; an I2C-attached IMU silently ignores the bit.
        *   The value is a **bitmask over runtime IMU instances**, and instances are assigned in order of *successful probe* — not by hwdef line number. Boards that list several candidate chips for different populations (Pixhawk6X lists 13 `IMU` lines against a 3-instance cap) still only ever fill instances 0..2, so the mask tracks slots, not lines. In practice set the same bits as `HAL_DEFAULT_INS_FAST_SAMPLE`: `define HAL_INS_HIGHRES_SAMPLE 3` for two IMUs, `7` for three.
        *   It is independent of fast sampling despite conventionally matching it.
        *   **Trade-off:** hi-res keeps each chip's normal range: the ICM42688 and IIM42652 stay at 16G and 2000dps, the IIM42653, ICM45686 and ICM56686 at 32G and 4000dps (the `if (highres_sampling)` block in the driver's `start()`, the same on 4.6.3). What it costs is a 20-byte FIFO sample instead of 16, so a quarter more SPI traffic per sample and a larger DMA-safe buffer. Declining it is legitimate — just do so deliberately. Reviewers: do not tell an author hi-res limits the range. #33427's second review said it would cap two IIM42653s at 16G, and the author had to correct it.

### 7.5. OSD & Flash
*   **OSD:** `define OSD_ENABLED 1`, `ROMFS_WILDCARD libraries/AP_OSD/fonts/font*.bin`.
*   **Logging:** `define HAL_LOGGING_DATAFLASH_ENABLED 1` (requires `SPIDEV dataflash ...`).

### 7.6. defaults.parm
*   **Purpose:** This file should be used **sparingly** - only for hardware-specific output assignments that cannot be set in `hwdef.dat`.
*   **Allowed:**
    *   `SERVO13_FUNCTION 120` - NeoPixel LED output on dedicated LED pad
    *   `FRAME_TYPE 12` (BetaflightX) on small copter boards whose ESC wiring is fixed to the Betaflight motor order — equivalent to `define HAL_FRAME_TYPE_DEFAULT 12` in `hwdef.dat`, either form is acceptable. `FRAME_CLASS` is still left to the user.
    *   `OSD_TYPE2 5` - MSP DisplayPort on an HD VTX port. There is **no** hwdef define for the second OSD, so `defaults.parm` is the only mechanism; 53 boards in tree do this. It must be backed by a UART defaulting to `SerialProtocol_MSP_DisplayPort`, or it enables a display with nothing driving it.
    *   `RELAY1_INVERTED` - likewise has no hwdef equivalent; `AP_Relay.cpp` offers only `RELAY1_PIN_DEFAULT` and `RELAY1_DEFAULT`.
*   **NOT Allowed (user preferences, or settable in `hwdef.dat` instead):**
    *   `MOT_PWM_TYPE`, `SERVO_DSHOT_ESC` - Motor/ESC configuration
    *   `FRAME_CLASS` - Vehicle class is the user's choice
    *   `NTF_LED_TYPES`, `NTF_LED_LEN` - LED configuration
    *   `OSD_TYPE` - use `define HAL_OSD_TYPE_DEFAULT` in hwdef.dat (this does **not** apply to `OSD_TYPE2`, which has no such define - see Allowed above)
    *   `BATT_MONITOR` - Use `HAL_BATT_MONITOR_DEFAULT` in hwdef.dat instead
    *   `SERIALn_PROTOCOL` - Use `define DEFAULT_SERIALn_PROTOCOL` in hwdef.dat instead
    *   Any RC, flight mode, or behavior parameters
*   **Reviewers: check before you call it a violation.** The test is whether a hwdef `define` actually exists for that parameter - `grep` the owning library for `<PARAM>_DEFAULT` / `HAL_<PARAM>_DEFAULT`, and count how many boards already set it in `defaults.parm`. Telling an author to delete a line that has nowhere else to live wastes their time.

### 7.7. Avoiding Redundant Defines
**Do NOT add defines that just set the default value.** Only add defines when changing from the default behavior.

**Commonly mistaken redundant defines:**
*   `HAL_HAVE_SAFETY_SWITCH 0` - Already the default for ChibiOS when no `HAL_GPIO_PIN_SAFETY_IN` is defined
*   `HAL_WATCHDOG_ENABLED_DEFAULT true/false` - Users can enable/disable via `BRD_OPTIONS` parameter (BOARD_OPTION_WATCHDOG). Only set if board requires non-default behavior.
*   `HAL_WITH_RAMTRON 1` - Only define if board has a RAMTRON/FRAM device with corresponding `SPIDEV` entry
*   `HAL_WITH_RTC_SRAM 1` - Not used in codebase, do not add
*   `HAL_WITH_DSP TRUE` - Defaults to enabled on boards with >1MB flash (H7, F7). Only set to FALSE to disable on small boards.
*   `HAL_CHIBIOS_ARCH_<BoardName>` — **only `HAL_CHIBIOS_ARCH_FMUV3` and `HAL_CHIBIOS_ARCH_FMUV6` are consumed by code** (`libraries/AP_BoardConfig/board_drivers.cpp`, for Pixhawk1-era IMU probing). Any other variant (e.g. `HAL_CHIBIOS_ARCH_<MyBoard>`) is dead: nothing reads it, and it just bloats every binary the board produces. Do not add it; remove it from existing boards if you touch them.

**Dead defines vs. inconsistent defines.** If a define appears in both `hwdef.dat` and `hwdef-bl.dat` with different spellings (e.g. `HAL_CHIBIOS_ARCH_FOO` vs `HAL_CHIBIOS_ARCH_FOO_REV2`), check whether *anything outside the board's own hwdef tree* reads it (`grep -r <NAME> libraries/ Tools/`). If the answer is zero hits, **delete both** rather than aligning the spelling — the spelling doesn't matter because nothing reads it. Only recommend "make them consistent" when the define is actually consumed somewhere.

**Defines nothing reads.** A `define` whose name appears in no source file has no effect, and the board silently behaves as if it were absent. Such defines are usually a missing `_DEFAULT` suffix (`HAL_FRAME_TYPE`, `HAL_BATT_MONITOR`, `RELAY2_PIN` are all in tree), a wrong driver name, or a plausible invention from a Betaflight port (`HAL_BUZZER_ACTIVE_LOW`, `HAL_PINIO_COUNT`). Grep for the name before adding it; `/hwdef-check` flags any it finds.

**General rule:** Before adding a `define`, check if it's already the default in:
*   `libraries/AP_HAL/board/chibios.h`
*   `libraries/AP_HAL_ChibiOS/hwdef/scripts/defaults.h`
*   `libraries/AP_SerialManager/AP_SerialManager.cpp` (for `DEFAULT_SERIALn_PROTOCOL`, `DEFAULT_SERIALn_BAUD`, `DEFAULT_SERIALn_OPTIONS`)
*   The relevant library's config header (e.g., `AP_BoardConfig_config.h`)

## 8. Documentation Standards (Reviewer Preferences)

### 8.1. Parameter Naming
*   **Battery:** **MANDATORY**: Use `BATT_AMP_PERVLT` instead of `BATT_CURR_SCALE` in the `README.md`.
    *   *Correct:* `BATT_AMP_PERVLT 40`
    *   *Incorrect:* `BATT_CURR_SCALE 40`
    *   *Note:* The `hwdef.dat` file still uses `HAL_BATT_CURR_SCALE`.
*   **ArduPilot Links:** Use ReStructuredText-style links for parameters to ensure they hyperlink correctly in the docs:
    *   `:ref:BATT_MONITOR<BATT_MONITOR>`
    *   `:ref:SERIAL1_PROTOCOL<SERIAL1_PROTOCOL>`

### 8.2. Structure & Specifications
*   **Specs List:** Use a detailed bulleted list for specifications:
    *   **Processor** (MCU, Flash)
    *   **Sensors** (IMU, Baro, Voltage/Current)
    *   **Power** (Input voltage, BECs)
    *   **Interfaces** (UARTs, PWM, I2C, USB, OSD, Camera inputs)
*   **Pinouts:**
    *   Include `## Pinout` and `## Wiring Diagram` (if applicable).
    *   Image format: `![Alt Text](filename.png)` or `[Board Name](filename.png)`.
*   **UART Mapping:**
    *   List `SERIALx` -> `UARTy` (Function).
    *   Note DMA capabilities if relevant.

### 8.3. RC Input
*   Explicitly list supported protocols (SBUS, DSM, CRSF).
*   Mention if specific parameters are needed (e.g., `SERIALn_OPTIONS` for FPort or half-duplex).

### 8.4. OSD
*   State "Built-in OSD" or "Analog OSD" using MAX7456.
*   Mention HD/Digital support (DisplayPort/MSP) on specific UARTs.

## 9. Standard README Text Blocks (Approved Language)

These templates match the approved language from the `chibios_hwdef.py --generate-readme` script.

### 9.1. Introduction (Template)
```markdown
# <Board Name> Flight Controller

The <Board Name> is a flight controller produced by [Manufacturer](URL), featuring <key highlights>.
```

**Key highlights to mention (pick 2-3 most notable):**
*   Processor type (e.g., "STM32H743 processor")
*   Dual IMUs if present (e.g., "dual ICM42688 IMUs for redundancy")
*   Notable interfaces (e.g., "7 UARTs, CAN bus, and analog OSD")
*   Target application if specific (e.g., "designed for fixed-wing aircraft")

**Example:**
```markdown
The Brahma H7 is a high-performance flight controller produced by [Manufacturer](URL), featuring an STM32H743 processor, dual ICM42688 IMUs for redundancy, and a full suite of interfaces including 7 UARTs, CAN bus, and analog OSD.
```

### 9.2. Features (Template)
```markdown
## Features

 - MCU - <MCU_TYPE> 32-bit processor running at <SPEED> MHz
 - Two <IMU_NAME> IMUs (if same type) OR list separately if different
 - <BARO_NAME> barometer
 - OSD - AT7456E (if present)
 - microSD card slot (or "flash-based logging" if dataflash)
 - <N>x UARTs
 - CAN support (if present)
 - <N>x PWM Outputs (<M> Motor Output, 1 LED)
```
**MCU Speed by series:** H7=480MHz, F7=216MHz, F4=168MHz

**Combining duplicate sensors:** If two devices are the same type, summarize on a single line:
*   "Two ICM42688-P IMUs" (not "IMU1 - ICM42688-P" + "IMU2 - ICM42688-P")
*   "Two DPS310 barometers" (if dual baro of same type)

### 9.3. UART Mapping (Template)
```markdown
## UART Mapping

The UARTs are marked Rn and Tn in the above pinouts. The Rn pin is the
receive pin for UARTn. The Tn pin is the transmit pin for UARTn.

 - SERIAL0 -> USB (MAVLink2)
 - SERIAL1 -> USART1 (<Protocol>, DMA-enabled)
 - SERIAL2 -> USART2 (<Protocol>)
```
**Protocol names:** Use human-readable names from `DEFAULT_SERIALn_PROTOCOL`:
- `SerialProtocol_MAVLink2` -> "MAVLink2"
- `SerialProtocol_GPS` -> "GPS"
- `SerialProtocol_RCIN` -> "RC Input"
- `SerialProtocol_ESCTelemetry` -> "ESC Telemetry"
- `SerialProtocol_MSP_DisplayPort` -> "DisplayPort"
- No protocol or `SerialProtocol_None` -> "Spare"

### 9.4. RC Input (Template - Detailed)
```markdown
## RC Input

The default RC input is configured on <UARTx>. RC could be applied instead to a different UART port such as <spare UARTs> and set
the protocol to receive RC data :ref:`SERIALn_PROTOCOL<SERIALn_PROTOCOL>` = 23 and change :ref:`SERIALx_PROTOCOL<SERIALx_PROTOCOL>`
to something other than '23'. For RC protocols other than unidirectional, the <UARTx>_TX pin will need to be used:

 - :ref:`SERIALx_PROTOCOL<SERIALx_PROTOCOL>` should be set to "23".
 - FPort would require :ref:`SERIALx_OPTIONS<SERIALx_OPTIONS>` be set to "15".
 - CRSF would require :ref:`SERIALx_OPTIONS<SERIALx_OPTIONS>` be set to "0".
 - SRXL2 would require :ref:`SERIALx_OPTIONS<SERIALx_OPTIONS>` be set to "4" and connects only the TX pin.
```

### 9.5. OSD Support (Template)
```markdown
## OSD Support

The <Board Name> supports OSD using OSD_TYPE 1 (MAX7456 driver)
```
If DisplayPort is available on a specific UART, add:
```markdown
and simultaneously DisplayPort using <UARTx> on the HD VTX connector.

## VTX Support

The SH1.0-6P connector supports a DJI Air Unit / HD VTX connection. Protocol defaults to DisplayPort. Pin 1 of the connector is 9v so
be careful not to connect this to a peripheral that can not tolerate this voltage.
```

### 9.6. PWM Output (Template)
```markdown
## PWM Output

The <Board Name> supports up to <N> PWM or DShot outputs. The pads for motor output
M1 to M<N> are provided on both the motor connectors and on separate pads, plus
separate pads for LED strip and other PWM outputs.

The PWM is in <N> groups:

 - PWM 1-2   in group1
 - PWM 3-4   in group2
 - PWM 5-6   in group3
 - PWM 7-10  in group4
 - PWM 11-12 in group5
 - PWM 13    in group6

Channels within the same group need to use the same output rate. If
any channel in a group uses DShot then all channels in the group need
to use DShot. Channels 1-10 support bi-directional dshot.
```

### 9.7. Battery Monitoring (Template)
```markdown
## Battery Monitoring

The board has a internal voltage sensor and connections on the ESC connector for an external current sensor input.
The voltage sensor can handle up to 6S LiPo batteries.

The default battery parameters are:

 - :ref:`BATT_MONITOR<BATT_MONITOR>` = <value>
 - :ref:`BATT_VOLT_PIN<BATT_VOLT_PIN__AP_BattMonitor_Analog>` = <pin>
 - :ref:`BATT_CURR_PIN<BATT_CURR_PIN__AP_BattMonitor_Analog>` = <pin> (CURR pin)
 - :ref:`BATT_VOLT_MULT<BATT_VOLT_MULT__AP_BattMonitor_Analog>` = <scale>
 - :ref:`BATT_AMP_PERVLT<BATT_AMP_PERVLT__AP_BattMonitor_Analog>` = <scale>
```

### 9.8. Second Battery Monitoring (Template)
```markdown
Pads for a second analog battery monitor are provided. To use:

 - :ref:`BATT2_MONITOR<BATT2_MONITOR>` 4
 - :ref:`BATT2_VOLT_PIN<BATT2_VOLT_PIN__AP_BattMonitor_Analog>` <pin>
 - :ref:`BATT2_CURR_PIN<BATT2_CURR_PIN__AP_BattMonitor_Analog>` <pin>
 - :ref:`BATT2_VOLT_MULT<BATT2_VOLT_MULT__AP_BattMonitor_Analog>` <scale>
 - :ref:`BATT2_AMP_PERVLT<BATT2_AMP_PERVLT__AP_BattMonitor_Analog>` as required
```

### 9.9. Analog RSSI Input (Template)
```markdown
## Analog RSSI input

Analog RSSI uses :ref:`RSSI_PIN<RSSI_PIN>` <pin>
```

### 9.10. Analog Airspeed Input (Template)
```markdown
## Analog AIRSPEED inputs

Analog Airspeed sensor would use ARSPD_PIN <pin>
```

### 9.11. Compass (Templates)
**Without builtin compass:**
```markdown
## Compass

The <Board Name> does not have a builtin compass, but you can attach an external compass using I2C on the SDA and SCL pads.
```

**With builtin compass:**
```markdown
## Compass

The <Board Name> has builtin compass. You can also attach an external compass using I2C on the SDA and SCL pads.
```

### 9.12. VTX Power Control (Template)
```markdown
## VTX power control

GPIO <N> controls the VTX BEC output to pins marked "9V" and is included on the HD VTX connector. Setting this GPIO low removes
voltage supply to this pin/pad. By default <RELAYn> is configured to control this pin and sets the GPIO high.
```

### 9.13. Camera Control (Template)
```markdown
## Camera control

GPIO <N> controls the camera output to the connectors marked "CAM1" and "CAM2". Setting this GPIO low switches the video output
from CAM1 to CAM2. By default <RELAYn> is configured to control this pin and sets the GPIO high.
```

### 9.14. Loading Firmware (Template)
```markdown
## Loading Firmware

Firmware for these boards can be found `here <https://firmware.ardupilot.org>`__ in sub-folders labeled "<Board Name>".

Initial firmware load can be done with DFU by plugging in USB with the
bootloader button pressed. Then you should load the "with_bl.hex"
firmware, using your favourite DFU loading tool.

Once the initial firmware is loaded you can update the firmware using
any ArduPilot ground station software. Updates should be done with the
*.apj firmware files.
```

### 9.15. FrSky Telemetry (Template)
```markdown
## FrSky Telemetry

FrSky Telemetry is supported using an unused UART, such as the Tx pin of <UARTy>.
You need to set the following parameters to enable support for FrSky S.PORT:

 - :ref:`SERIALy_PROTOCOL<SERIALy_PROTOCOL>` 10
 - :ref:`SERIALy_OPTIONS<SERIALy_OPTIONS>` 7
```

### 9.16. CAN Port (Template)
```markdown
## CAN

The <Board Name> has a CAN port for DroneCAN peripherals such as GPS, compass, airspeed, and rangefinder.
```

## 10. hwdef.dat Formatting & Style Guide

To ensure maintainability and human-readability, `hwdef.dat` files must adhere to the following structural and commenting standards.

### 10.1. Sectioning
Use distinct separator comments to divide the file into logical blocks.
```bash
# ---------------- MCU & System ----------------
...
# ----------------- SPI Bus --------------------
...
# ----------------- I2C Bus --------------------
...
# ----------------- UARTs ----------------------
...
# ----------------- PWM & GPIO -----------------
```

### 10.2. Commenting Rules
*   **Inline Comments:** Use `#` to explain specific assignments, especially for non-obvious pins.
    *   `PC4 PRESSURE_SENS ADC1 SCALE(2) # External Airspeed`
*   **Peripheral Context:** Explicitly state what is connected to buses.
    *   `# SPI1 - Internal ICM42688 IMU`
    *   `# USART1 - RC Input (SBUS/CRSF)`
*   **DMA Explanation:** If disabling DMA, explain why.
    *   `PB9 UART4_TX UART4 NODMA # Shared DMA resource with SPI3`

### 10.3. Grouping
*   **Keep related pins together.** Do not scatter pins for the same UART or Timer across the file.
*   **Logic Flow:** Follow the flow: System -> Comms (SPI/I2C/UART) -> IO (PWM/GPIO) -> ADC.

## 11. Troubleshooting

### 11.1. Compilation Errors
*   **Missing MAVLink Headers (`fatal error: include/mavlink/v2.0/...`):
    *   *Cause:* Submodules are not initialized or out of sync.
    *   *Fix:* Run `git submodule update --init --recursive`. If that fails, manually generate headers: `python3 modules/mavlink/pymavlink/tools/mavgen.py --lang=C --wire-protocol=2.0 --output=build/<Board>/include/mavlink/v2.0 modules/mavlink/message_definitions/v1.0/all.xml`.

### 11.2. Configuration Errors
*   **Missing Board ID (`ValueError: Unable to map ... to a board ID`):
    *   *Cause:* The `APJ_BOARD_ID` in `hwdef.dat` is not listed in the central registry.
    *   *Fix:* Add the new ID to `Tools/AP_Bootloader/board_types.txt`. Ensure no duplicates.

### 11.3. Build Failures
*   **Bootloader Missing (`Error: Bootloader ... does not exist`):
    *   *Cause:* The main firmware build requires the bootloader binary to be present for embedding (if enabled).
    *   *Fix:* Build the bootloader explicitly: `Tools/scripts/build_bootloaders.py <BoardName>`.

## 12. Hardware Design Review (for REVIEW.md)

When reviewing hardware designs or creating a `REVIEW.md` file, check these critical elements:

### 12.1. MCU Power Supply (CRITICAL)
*   **H7 VCAP Capacitors:** STM32H7 MCUs require 2.2µF ceramic capacitors on VCAP pins for the internal LDO regulator. Using 100nF (common in F4/F7 designs) causes instability. Reference: ST AN5096, datasheet section "Power supply scheme".
*   **Decoupling:** Each VDD pin needs a 100nF ceramic capacitor close to the pin.
*   **Bulk Capacitance:** 4.7µF-10µF on main 3.3V rail.

### 12.2. IMU Power and Decoupling
*   **Separate AVDD/VDD:** High-performance IMUs like ICM-45686 require separate analog and digital power pins with individual decoupling.
*   **AVDD Filtering:** Analog VDD requires a ferrite bead + 100nF capacitor for noise rejection.
*   **Placement:** Decoupling capacitors must be within 2mm of the IMU pins.
*   **Reference:** Check IMU datasheet "Application Circuit" or "Power Supply" sections. Also see [TDK InvenSense IMU PCB Design and MEMS Assembly Guidelines (AN-000393)](https://invensense.tdk.com/wp-content/uploads/2024/03/AN-000393_TDK-InvenSense-IMU-PCB-Design-and-MEMS-Assembly-Guidelines.pdf) for comprehensive layout recommendations.
*   **DRDY Interrupts (Low Priority):** ArduPilot uses FIFO-based IMU access, not interrupt-driven sampling. DRDY pins are optional and their absence does not impact flight performance. Do not emphasize DRDY as a hardware issue.

### 12.3. Crystal Oscillator
*   **Load Capacitors:** Calculate using formula: `CL = (C1 × C2)/(C1 + C2) + Cstray`. Typical Cstray is 2-5pF. Verify against crystal datasheet load capacitance spec.
*   **H7 HSE:** Typically 8MHz, 10-20pF load capacitance.
*   **LSE (32.768kHz):** Low ESR crystals require smaller caps (typically 6.8pF-15pF).
*   **Reference:** ST AN2867 "Oscillator design guide".

### 12.4. CAN Bus
*   **Termination:** 120Ω termination at each end of the bus. Flight controller should have termination if it's a bus endpoint.
    *   **Best practice:** Make termination software-configurable via GPIO controlling a MOSFET switch. This allows users to enable/disable termination via parameters without hardware modification.
    *   **Alternative:** Solder jumpers to allow manual termination enable/disable.
    *   **Avoid:** Fixed always-on termination that cannot be disabled.
*   **Common-Mode Filtering:** 47nF capacitors from CAN_H and CAN_L to ground for EMI immunity.
*   **Transceiver Selection:** TJA1462 or similar automotive-grade transceivers recommended.

### 12.5. Package-Specific Limitations
*   **Check the pin table, do not reason from pin count.** "Peripheral X is unavailable on the N-pin package" is almost always wrong as stated. A peripheral's *internal* channels never depend on the package, and an external input is only unavailable if the pin it lives on is not bonded. Establish which of the two you are talking about before writing it down.
*   **ADC3 on 100-pin STM32H743 (LQFP100):** ADC3's *external* inputs are unavailable, because ArduPilot maps them only to port F and port H pins (`PF3`-`PF10`, `PH2`-`PH5`) and neither port is bonded on LQFP100. ADC3's *internal* channels are unaffected.
*   **HAL_WITH_MCU_MONITORING:** uses ADC3's internal VSENSE/VREFINT/VBAT channels, which are not pins, so it works on **every** package including LQFP100. It is set by the MCU definition (`STM32H743xx.py` and the other H7 scripts, in their `DEFINES` block), not per board. Do not set it in a hwdef (redundant, §7.7), and do not disable it or recommend a bigger package on the mistaken grounds that "ADC3 is not available".
*   **`PA0`/`PA1`/`PC2`/`PC3` on STM32H7 — the `_C` pads:** on every LQFP H7 package the bonded pad is the `_C` variant (`PC2_C` is pin 17 on LQFP100); the plain pad exists only on the largest BGA. Datasheet Note 6 states there is a direct path between `Pxy_C` and `Pxy` through an analog switch, and that **`Pxy` alternate functions are available on `Pxy_C` when the switch is closed**. Closed is the reset state and ArduPilot never writes `SYSCFG_PMCR`, so `PC2`/`PC3` work as `ADC1_INP12`/`ADC1_INP13` normally. Do **not** claim these pins are unusable on a 100-pin part; CUAV-7-Nano ships reading `PC2 BATT_VOLTAGE_SENS ADC1`. Note the `_C` pads are rated 1mA max, which is irrelevant for a divider into an ADC but rules out driving loads.
*   **Trust `STM32<MCU>xx.py` over the vendor schematic's net labels.** A schematic labelling `PC2` as `ADC3_INP0` is describing one of its functions, not the only one. The `ADC1_map`/`ADC2_map`/`ADC3_map` dicts in the MCU script are what the generator actually resolves, and a pin absent from `ADC3_map` cannot be written as `ADC3` in a hwdef at all.
*   **Pin Alternates:** Verify alternate functions are available on the specific package.
*   **Reference:** MCU datasheet "Pinouts and pin descriptions" chapter, and its footnotes - cite the note number you actually read.

### 12.6. REVIEW.md Best Practices
*   **Verify all external links:** Before finalizing a REVIEW.md, verify that all datasheet URLs are accessible. Manufacturer websites frequently reorganize and break links.
*   **Use official sources:** Prefer manufacturer direct links over distributor mirrors when possible.
*   **Include document references:** When citing datasheet sections, include section numbers (e.g., "Section 8.4") so readers can find the information even if page numbers change.

## 13. DMA Verification & Optimization

### 13.1. General DMA Requirements (All MCUs)
Certain peripherals have strict or high-priority DMA requirements for reliable operation:
*   **RC Input (CRITICAL):** `USARTn_RX` **MUST** have DMA for high-rate protocols (CRSF/ELRS) or those requiring precision (inverted SBUS).
*   **GPS (HIGH):** Should have DMA for high baud rates. If `NODMA` is unavoidable for *all* GPS UARTs on the board, the **user** can force ublox to 115200 by setting `GPS_DRV_OPTIONS` bit 2 (value `4`). Caveats:
    *   `GPS_DRV_OPTIONS` is a single global parameter on `AP_GPS` (see `libraries/AP_GPS/AP_GPS.cpp` `_DRV_OPTIONS`), so the bit applies to every GPS instance. On a board with one DMA-enabled GPS and one `NODMA` GPS, do **not** recommend this — it would needlessly throttle the working port.
    *   This is end-user advice, not something the hwdef can set. Don't put it in `defaults.parm` (it's a user preference per §7.6).
*   **HD VTX (HIGH):** MSP DisplayPort and high-rate telemetry require high bandwidth; prioritize DMA.
*   **DShot (HIGH):** Motor timers must have DMA for bi-directional communication.
*   **ESC Telemetry (LOW):** Does **not** require DMA if the board supports bi-directional DShot (as DShot provides the primary telemetry path).

### 13.2. Verification Process
DMA channel allocation is dynamic. To verify all critical peripherals got a DMA channel:
1.  Run `./waf configure --board <BoardName>`.
2.  Open the generated header: `build/<BoardName>/hwdef.h`.
3.  Search for the string `//` (comments) next to line definitions or `HAL_..._DMA_STREAM`.
4.  Look for the resolver's note `// Note: The following peripherals can't be resolved for DMA: [...]`, its only report of a peripheral it found no stream for, and for `// shared` on the stream defines. `NODMA`-tagged peripherals are never requested, so they do not appear in the note.

### 13.3. F4/F7 MCU Specifics
F4 and F7 MCUs have rigid DMA maps compared to the flexible DMAMUX on H7. Conflicts are common.

1.  **Prioritize Fast/Time-Critical:** Ensure Timers, SPI (IMU), and SDIO/SDMMC have DMA.
2.  **Sacrifice Slow Peripherals:**
    *   **I2C:** Often safe to use `NODMA I2C*` or `define STM32_I2C_USE_DMA FALSE`.
    *   **Low-Priority UARTs:** Telemetry (standard MAVLink), Spare ports, and **ESC Telemetry** (if using bi-directional DShot) can run without DMA. Add `NODMA` (e.g., `PA9 USART1_TX USART1 NODMA`).

### 13.4. Resolution
If a critical peripheral is missing DMA:
*   **Conflict Resolution:** Add `NODMA` to *less* critical peripherals in `hwdef.dat` to free up streams.
*   **Prioritization:** Use `DMA_PRIORITY <Peripheral>*` to force allocation.
*   **Sharing:** Use `DMA_NOSHARE <Peripheral>*` to prevent critical devices (like IMU SPI) from sharing with slow ones.
