/* M3 发射端固件骨架：STM32F103C8T6 + LD2410C + JDY-29
 *
 * 功能：
 *  - USART2 (PA3 RX <- 雷达 TX, PA2 TX -> 雷达 RX) 256000 8N1 接收 LD2410C 普通模式 0x02 帧
 *  - USART1 (PA9 TX -> JDY RXD, PA10 RX <- JDY TXD) 9600 8N1 发送 11 字节应用层帧
 *  - RTC 每日 19:00–22:00 窗口（TX_WINDOW_* 宏可调；测试期 TX_WINDOW_FULL_DAY=1 时 24 h 恒开），
 *    窗口内 5 Hz + 状态变化立即补发 +
 *    State=0 心跳；雷达 8 s 无有效数据置 Flags bit1
 *  - PC13 板载 LED（低电平点亮）：窗口内亮，窗口外灭
 *  - Phase 2 可选：TX_RADAR_POWER_GATE=1 时 PA4 高电平给雷达 5V 高边开关上电
 *
 * 本文件为 STM32Cube HAL 风格骨架，需与 STM32F1 HAL 驱动（stm32f1xx_hal_*.c）、
 * CMSIS 设备头与启动文件一起构建，详见 README.md。核心解析/组帧/调度逻辑在
 * ld2410_parse.c / frame_encode.c / tx_schedule.c 中，不依赖 HAL，可主机测试。
 */
#include "stm32f1xx_hal.h"

#include <string.h>

#include "frame_encode.h"
#include "ld2410_parse.h"
#include "radar_config.h"
#include "tx_schedule.h"

#ifndef TX_RADAR_POWER_GATE
#define TX_RADAR_POWER_GATE 0
#endif

#ifndef TX_EXTERNAL_IRQ_HANDLERS
#define TX_EXTERNAL_IRQ_HANDLERS 0
#endif

/* RTC 首次上电（备份域无有效标记）时的默认时间：直接落在窗口起点，便于台架验证。
 * 实际部署需在 VBAT 备份域或调试器中设置真实时间；见 README 已知限制。 */
#define TX_RTC_DEFAULT_YEAR 26u
#define TX_RTC_DEFAULT_MONTH 1u
#define TX_RTC_DEFAULT_DATE 1u
#define TX_RTC_DEFAULT_WEEKDAY RTC_WEEKDAY_THURSDAY
#define TX_RTC_DEFAULT_HOUR TX_WINDOW_START_HOUR
#define TX_RTC_DEFAULT_MINUTE TX_WINDOW_START_MINUTE
#define TX_RTC_DEFAULT_SECOND 0u

#define TX_RTC_BACKUP_MAGIC 0x544C3031u /* "TL01" */
#define TX_RTC_BACKUP_REG RTC_BKP_DR1

#define TX_UART1_BAUD 9600u
#define TX_UART2_BAUD 256000u
#define TX_UART1_TX_TIMEOUT_MS 50u

/* USART2 RX 中断环形缓冲：雷达 10 Hz × 23B，远低于 256B 容量。 */
#define RX_RING_SIZE 256u
#define RX_RING_MASK (RX_RING_SIZE - 1u)

UART_HandleTypeDef huart1;
UART_HandleTypeDef huart2;
RTC_HandleTypeDef hrtc;

volatile uint32_t g_radar_cfg_acks;
volatile uint32_t g_radar_cfg_failures;

static volatile uint8_t g_rx_ring[RX_RING_SIZE];
static volatile uint16_t g_rx_head;
static volatile uint16_t g_rx_tail;
static uint8_t g_uart2_rx_byte;

static void Error_Handler(void);
static void SystemClock_Config(void);
static void MX_GPIO_Init(void);
static void MX_RTC_Init(void);
static void MX_USART1_UART_Init(void);
static void MX_USART2_UART_Init(void);
static int radar_cfg_send_wait_ack(const uint8_t *frame, size_t len, uint16_t cmd,
                                   uint32_t timeout_ms);
static void radar_config_apply(void);

int main(void)
{
    ld2410_parser_t parser;
    tx_scheduler_t sched;
    int window_was_open = 0;

    HAL_Init();
    SystemClock_Config();
    MX_GPIO_Init();
    MX_RTC_Init();
    MX_USART1_UART_Init();
    MX_USART2_UART_Init();

    /* 上电配置 LD2410C：无人持续时间缩短、各距离门灵敏度提高（配置掉电保存）。
     * 必须在开启 USART2 接收中断前进行；失败不影响后续按默认参数读帧。 */
    radar_config_apply();

    ld2410_parser_init(&parser);
    tx_scheduler_init(&sched);

    /* 启动 USART2 单字节接收中断（回调中自动重装）。 */
    if (HAL_UART_Receive_IT(&huart2, &g_uart2_rx_byte, 1u) != HAL_OK) {
        Error_Handler();
    }

    for (;;) {
        uint32_t now_ms = HAL_GetTick();
        RTC_TimeTypeDef time;
        RTC_DateTypeDef date;
        if (HAL_RTC_GetTime(&hrtc, &time, RTC_FORMAT_BIN) != HAL_OK) {
            Error_Handler();
        }
        /* F1 HAL 要求 GetTime 后读取 Date 以解锁影子寄存器。 */
        if (HAL_RTC_GetDate(&hrtc, &date, RTC_FORMAT_BIN) != HAL_OK) {
            Error_Handler();
        }
        int window = tx_window_is_open((uint8_t)time.Hours, (uint8_t)time.Minutes);

        if (window != window_was_open) {
#if TX_RADAR_POWER_GATE
            HAL_GPIO_WritePin(GPIOA, GPIO_PIN_4, window ? GPIO_PIN_SET : GPIO_PIN_RESET);
#endif
            if (!window) {
                ld2410_parser_init(&parser);
            }
            window_was_open = window;
        }
        HAL_GPIO_WritePin(GPIOC, GPIO_PIN_13, window ? GPIO_PIN_RESET : GPIO_PIN_SET);

        if (window) {
            while (g_rx_tail != g_rx_head) {
                uint8_t byte = g_rx_ring[g_rx_tail];
                g_rx_tail = (uint16_t)((g_rx_tail + 1u) & RX_RING_MASK);
                ld2410_frame_t frame;
                if (ld2410_parser_push_byte(&parser, byte, &frame)) {
                    tx_scheduler_on_radar_frame(&sched, &frame, now_ms);
                }
            }
        } else {
            g_rx_tail = g_rx_head; /* 窗口外丢弃雷达字节（Phase1 雷达仍上电） */
        }

        tx_report_t report;
        if (tx_scheduler_tick(&sched, now_ms, window, &report)) {
            uint8_t wire[WIRE_LEN];
            frame_encode(&report, wire);
            /* 11 字节 @9600 8N1 ≈ 11.5 ms；阻塞发送期间 USART2 中断仍写入环形缓冲。 */
            if (HAL_UART_Transmit(&huart1, wire, (uint16_t)WIRE_LEN, TX_UART1_TX_TIMEOUT_MS) != HAL_OK) {
                /* 发送超时/忙不阻塞主循环；下一周期仍会按调度重试（seq 已消耗）。 */
            }
        }
    }
}

/* 发送一条 LD2410C 配置命令并等待成功 ACK（FD FC FB FA ... 04 03 02 01）。 */
static int radar_cfg_send_wait_ack(const uint8_t *frame, size_t len, uint16_t cmd,
                                   uint32_t timeout_ms)
{
    uint8_t ack[64];
    size_t n = 0u;

    if (frame == NULL || len == 0u) {
        g_radar_cfg_failures++;
        return 0;
    }
    if (HAL_UART_Transmit(&huart2, (uint8_t *)frame, (uint16_t)len, 100u) != HAL_OK) {
        g_radar_cfg_failures++;
        return 0;
    }
    uint32_t start = HAL_GetTick();
    while ((HAL_GetTick() - start) < timeout_ms) {
        uint8_t b;
        if (HAL_UART_Receive(&huart2, &b, 1u, 5u) == HAL_OK) {
            if (n < sizeof(ack)) {
                ack[n++] = b;
            } else {
                memmove(ack, ack + 1u, sizeof(ack) - 1u);
                ack[sizeof(ack) - 1u] = b;
            }
            if (radar_ack_find(ack, n, cmd)) {
                g_radar_cfg_acks++;
                return 1;
            }
        }
    }
    g_radar_cfg_failures++;
    return 0;
}

static void radar_config_apply(void)
{
    uint8_t f[RADAR_CMD_FRAME_MAX];
    size_t n;
    int ok = 0;

    HAL_Delay(600u); /* 雷达冷启动时间；若仅 STM32 复位则无害 */

    for (uint8_t attempt = 0u; attempt < 8u && !ok; attempt++) {
        n = radar_cmd_enter_config(f, sizeof(f));
        ok = radar_cfg_send_wait_ack(f, n, RADAR_CMD_ENTER_CONFIG, 250u);
        if (!ok) {
            HAL_Delay(150u);
        }
    }
    if (!ok) {
        return; /* 雷达未响应配置：保持默认参数继续工作 */
    }

    n = radar_cmd_set_max_dist_duration(f, sizeof(f),
                                        RADAR_MAX_MOVE_GATE, RADAR_MAX_STILL_GATE,
                                        RADAR_NO_ONE_DURATION_SEC);
    (void)radar_cfg_send_wait_ack(f, n, RADAR_CMD_SET_MAX_DIST_DURATION, 300u);

    for (uint8_t gate = 0u; gate < RADAR_GATE_COUNT; gate++) {
        n = radar_cmd_set_gate_sens(f, sizeof(f), gate,
                                    radar_motion_sens[gate], radar_static_sens[gate]);
        (void)radar_cfg_send_wait_ack(f, n, RADAR_CMD_SET_GATE_SENS, 200u);
    }

    n = radar_cmd_restart(f, sizeof(f));
    if (radar_cfg_send_wait_ack(f, n, RADAR_CMD_RESTART, 400u)) {
        HAL_Delay(1200u); /* 等待雷达重启并恢复普通模式上报 */
    } else {
        n = radar_cmd_exit_config(f, sizeof(f));
        (void)HAL_UART_Transmit(&huart2, f, (uint16_t)n, 100u);
        HAL_Delay(150u);
    }
}

void HAL_UART_RxCpltCallback(UART_HandleTypeDef *huart)
{
    if (huart->Instance == USART2) {
        uint16_t next = (uint16_t)((g_rx_head + 1u) & RX_RING_MASK);
        if (next != g_rx_tail) {
            g_rx_ring[g_rx_head] = g_uart2_rx_byte;
            g_rx_head = next;
        }
        (void)HAL_UART_Receive_IT(&huart2, &g_uart2_rx_byte, 1u);
    }
}

void HAL_UART_ErrorCallback(UART_HandleTypeDef *huart)
{
    if (huart->Instance == USART2) {
        (void)HAL_UART_Receive_IT(&huart2, &g_uart2_rx_byte, 1u);
    }
}

void HAL_UART_MspInit(UART_HandleTypeDef *uartHandle)
{
    GPIO_InitTypeDef gpio = {0};

    if (uartHandle->Instance == USART1) {
        __HAL_RCC_USART1_CLK_ENABLE();
        __HAL_RCC_GPIOA_CLK_ENABLE();
        /* PA9 = USART1_TX -> JDY-29 RXD */
        gpio.Pin = GPIO_PIN_9;
        gpio.Mode = GPIO_MODE_AF_PP;
        gpio.Speed = GPIO_SPEED_FREQ_HIGH;
        HAL_GPIO_Init(GPIOA, &gpio);
        /* PA10 = USART1_RX <- JDY-29 TXD */
        gpio.Pin = GPIO_PIN_10;
        gpio.Mode = GPIO_MODE_INPUT;
        gpio.Pull = GPIO_NOPULL;
        HAL_GPIO_Init(GPIOA, &gpio);
    } else if (uartHandle->Instance == USART2) {
        __HAL_RCC_USART2_CLK_ENABLE();
        __HAL_RCC_GPIOA_CLK_ENABLE();
        /* PA2 = USART2_TX -> 雷达 RX */
        gpio.Pin = GPIO_PIN_2;
        gpio.Mode = GPIO_MODE_AF_PP;
        gpio.Speed = GPIO_SPEED_FREQ_HIGH;
        HAL_GPIO_Init(GPIOA, &gpio);
        /* PA3 = USART2_RX <- 雷达 TX */
        gpio.Pin = GPIO_PIN_3;
        gpio.Mode = GPIO_MODE_INPUT;
        gpio.Pull = GPIO_NOPULL;
        HAL_GPIO_Init(GPIOA, &gpio);

        HAL_NVIC_SetPriority(USART2_IRQn, 1, 0);
        HAL_NVIC_EnableIRQ(USART2_IRQn);
    }
}

void HAL_RTC_MspInit(RTC_HandleTypeDef *rtcHandle)
{
    if (rtcHandle->Instance == RTC) {
        /* STM32F1: RTC/BKP 寄存器受 PWR_CR.DBP 保护，且需先开 BKP 时钟；须在 RTC 初始化/写时间前使能。 */
        HAL_PWR_EnableBkUpAccess();
        __HAL_RCC_BKP_CLK_ENABLE();
        __HAL_RCC_RTC_ENABLE();
    }
}

static void MX_USART1_UART_Init(void)
{
    huart1.Instance = USART1;
    huart1.Init.BaudRate = TX_UART1_BAUD;
    huart1.Init.WordLength = UART_WORDLENGTH_8B;
    huart1.Init.StopBits = UART_STOPBITS_1;
    huart1.Init.Parity = UART_PARITY_NONE;
    huart1.Init.Mode = UART_MODE_TX_RX;
    huart1.Init.HwFlowCtl = UART_HWCONTROL_NONE;
    huart1.Init.OverSampling = UART_OVERSAMPLING_16;
    if (HAL_UART_Init(&huart1) != HAL_OK) {
        Error_Handler();
    }
}

static void MX_USART2_UART_Init(void)
{
    huart2.Instance = USART2;
    huart2.Init.BaudRate = TX_UART2_BAUD;
    huart2.Init.WordLength = UART_WORDLENGTH_8B;
    huart2.Init.StopBits = UART_STOPBITS_1;
    huart2.Init.Parity = UART_PARITY_NONE;
    huart2.Init.Mode = UART_MODE_TX_RX;
    huart2.Init.HwFlowCtl = UART_HWCONTROL_NONE;
    huart2.Init.OverSampling = UART_OVERSAMPLING_16;
    if (HAL_UART_Init(&huart2) != HAL_OK) {
        Error_Handler();
    }
}

static void MX_GPIO_Init(void)
{
    GPIO_InitTypeDef gpio = {0};

    __HAL_RCC_GPIOC_CLK_ENABLE();
    __HAL_RCC_GPIOA_CLK_ENABLE();

    /* PC13 板载 LED，低电平点亮；初始灭。 */
    HAL_GPIO_WritePin(GPIOC, GPIO_PIN_13, GPIO_PIN_SET);
    gpio.Pin = GPIO_PIN_13;
    gpio.Mode = GPIO_MODE_OUTPUT_PP;
    gpio.Pull = GPIO_NOPULL;
    gpio.Speed = GPIO_SPEED_FREQ_LOW;
    HAL_GPIO_Init(GPIOC, &gpio);

#if TX_RADAR_POWER_GATE
    /* Phase 2：PA4 高 -> NPN 导通 -> PMOS 导通 -> 雷达 5V 上电。上电初始关闭。 */
    HAL_GPIO_WritePin(GPIOA, GPIO_PIN_4, GPIO_PIN_RESET);
    gpio.Pin = GPIO_PIN_4;
    gpio.Mode = GPIO_MODE_OUTPUT_PP;
    gpio.Pull = GPIO_NOPULL;
    gpio.Speed = GPIO_SPEED_FREQ_LOW;
    HAL_GPIO_Init(GPIOA, &gpio);
#endif
}

static void MX_RTC_Init(void)
{
    RTC_TimeTypeDef sTime = {0};
    RTC_DateTypeDef sDate = {0};

    hrtc.Instance = RTC;
    /* STM32F1 RTC 仅有单个 20 位预分频器：LSE 32768 Hz / (32767+1) = 1 Hz */
    hrtc.Init.AsynchPrediv = 32767u;
    hrtc.Init.OutPut = RTC_OUTPUTSOURCE_NONE;
    if (HAL_RTC_Init(&hrtc) != HAL_OK) {
        Error_Handler();
    }

    HAL_PWR_EnableBkUpAccess();
    if (HAL_RTCEx_BKUPRead(&hrtc, TX_RTC_BACKUP_REG) != TX_RTC_BACKUP_MAGIC) {
        sTime.Hours = TX_RTC_DEFAULT_HOUR;
        sTime.Minutes = TX_RTC_DEFAULT_MINUTE;
        sTime.Seconds = TX_RTC_DEFAULT_SECOND;
        if (HAL_RTC_SetTime(&hrtc, &sTime, RTC_FORMAT_BIN) != HAL_OK) {
            Error_Handler();
        }
        sDate.Year = TX_RTC_DEFAULT_YEAR;
        sDate.Month = TX_RTC_DEFAULT_MONTH;
        sDate.Date = TX_RTC_DEFAULT_DATE;
        sDate.WeekDay = TX_RTC_DEFAULT_WEEKDAY;
        if (HAL_RTC_SetDate(&hrtc, &sDate, RTC_FORMAT_BIN) != HAL_OK) {
            Error_Handler();
        }
        HAL_RTCEx_BKUPWrite(&hrtc, TX_RTC_BACKUP_REG, TX_RTC_BACKUP_MAGIC);
    }
}

/* Blue Pill：HSE 8 MHz × PLL9 = 72 MHz；APB1=36 MHz（USART2），APB2=72 MHz（USART1）；
 * RTC 时钟源 LSE 32.768 kHz。 */
static void SystemClock_Config(void)
{
    RCC_OscInitTypeDef osc = {0};
    RCC_ClkInitTypeDef clk = {0};
    RCC_PeriphCLKInitTypeDef periph = {0};

    __HAL_RCC_PWR_CLK_ENABLE();
    /* STM32F1 无电压调节档位配置，无需 __HAL_PWR_VOLTAGESCALING_CONFIG */

    osc.OscillatorType = RCC_OSCILLATORTYPE_HSE | RCC_OSCILLATORTYPE_LSE;
    osc.HSEState = RCC_HSE_ON;
    osc.LSEState = RCC_LSE_ON;
    /* 注意：HSEPredivValue 仅 STM32F105/107 互联型有，F103 不可设置该字段 */
    osc.PLL.PLLState = RCC_PLL_ON;
    osc.PLL.PLLSource = RCC_PLLSOURCE_HSE;
    osc.PLL.PLLMUL = RCC_PLL_MUL9;
    if (HAL_RCC_OscConfig(&osc) != HAL_OK) {
        Error_Handler();
    }

    clk.ClockType = RCC_CLOCKTYPE_HCLK | RCC_CLOCKTYPE_SYSCLK |
                    RCC_CLOCKTYPE_PCLK1 | RCC_CLOCKTYPE_PCLK2;
    clk.SYSCLKSource = RCC_SYSCLKSOURCE_PLLCLK;
    clk.AHBCLKDivider = RCC_SYSCLK_DIV1;
    clk.APB1CLKDivider = RCC_HCLK_DIV2;
    clk.APB2CLKDivider = RCC_HCLK_DIV1;
    if (HAL_RCC_ClockConfig(&clk, FLASH_LATENCY_2) != HAL_OK) {
        Error_Handler();
    }

    periph.PeriphClockSelection = RCC_PERIPHCLK_RTC;
    periph.RTCClockSelection = RCC_RTCCLKSOURCE_LSE;
    if (HAL_RCCEx_PeriphCLKConfig(&periph) != HAL_OK) {
        Error_Handler();
    }
}

#if !TX_EXTERNAL_IRQ_HANDLERS
/* 独立构建用中断入口；若并入 CubeMX 工程（stm32f1xx_it.c 已生成同名函数），
 * 编译时定义 TX_EXTERNAL_IRQ_HANDLERS=1 或删除本段。 */
void SysTick_Handler(void)
{
    HAL_IncTick();
}

void USART2_IRQHandler(void)
{
    HAL_UART_IRQHandler(&huart2);
}
#endif

static void Error_Handler(void)
{
    __disable_irq();
    for (;;) {
    }
}
