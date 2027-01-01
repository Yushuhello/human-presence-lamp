/* 仅用于无 STM32CubeF1 HAL 时的 main.c 语法/类型检查（-fsyntax-only 或 -c）。
 * 不是 HAL 替代品，不能链接；真实构建请使用 STM32CubeF1 HAL 官方头文件。 */
#ifndef STM32F1XX_HAL_STUB_H
#define STM32F1XX_HAL_STUB_H

#include <stdint.h>

typedef enum { HAL_OK = 0, HAL_ERROR = 1, HAL_BUSY = 2, HAL_TIMEOUT = 3 } HAL_StatusTypeDef;

typedef struct { uint32_t dummy; } USART_TypeDef;
typedef struct { uint32_t dummy; } RTC_TypeDef;
typedef struct { uint32_t dummy; } GPIO_TypeDef;

extern USART_TypeDef tx_stub_usart1;
extern USART_TypeDef tx_stub_usart2;
extern RTC_TypeDef tx_stub_rtc;
extern GPIO_TypeDef tx_stub_gpioa;
extern GPIO_TypeDef tx_stub_gpioc;

#define USART1 (&tx_stub_usart1)
#define USART2 (&tx_stub_usart2)
#define RTC (&tx_stub_rtc)
#define GPIOA (&tx_stub_gpioa)
#define GPIOC (&tx_stub_gpioc)

#define GPIO_PIN_2 (1u << 2)
#define GPIO_PIN_3 (1u << 3)
#define GPIO_PIN_4 (1u << 4)
#define GPIO_PIN_9 (1u << 9)
#define GPIO_PIN_10 (1u << 10)
#define GPIO_PIN_13 (1u << 13)
#define GPIO_MODE_OUTPUT_PP 1u
#define GPIO_MODE_AF_PP 2u
#define GPIO_MODE_INPUT 3u
#define GPIO_NOPULL 0u
#define GPIO_SPEED_FREQ_LOW 1u
#define GPIO_SPEED_FREQ_HIGH 2u
#define GPIO_PIN_RESET 0u
#define GPIO_PIN_SET 1u

typedef struct {
    uint32_t Pin;
    uint32_t Mode;
    uint32_t Pull;
    uint32_t Speed;
} GPIO_InitTypeDef;

typedef struct {
    uint32_t BaudRate;
    uint32_t WordLength;
    uint32_t StopBits;
    uint32_t Parity;
    uint32_t Mode;
    uint32_t HwFlowCtl;
    uint32_t OverSampling;
} UART_InitTypeDef;

typedef struct {
    USART_TypeDef *Instance;
    UART_InitTypeDef Init;
} UART_HandleTypeDef;

#define UART_WORDLENGTH_8B 0u
#define UART_STOPBITS_1 0u
#define UART_PARITY_NONE 0u
#define UART_MODE_TX_RX 3u
#define UART_HWCONTROL_NONE 0u
#define UART_OVERSAMPLING_16 0u

typedef struct {
    uint32_t HourFormat;
    uint32_t AsynchPrediv;
    uint32_t SynchPrediv;
    uint32_t OutPut;
    uint32_t OutPutPolarity;
    uint32_t OutPutType;
} RTC_InitTypeDef;

typedef struct {
    RTC_TypeDef *Instance;
    RTC_InitTypeDef Init;
} RTC_HandleTypeDef;

typedef struct {
    uint8_t Hours;
    uint8_t Minutes;
    uint8_t Seconds;
} RTC_TimeTypeDef;

typedef struct {
    uint8_t WeekDay;
    uint8_t Month;
    uint8_t Date;
    uint8_t Year;
} RTC_DateTypeDef;

#define RTC_HOURFORMAT_24 0u
#define RTC_OUTPUT_DISABLE 0u
#define RTC_OUTPUT_POLARITY_HIGH 0u
#define RTC_OUTPUT_TYPE_OPEN_DRAIN 0u
#define RTC_FORMAT_BIN 0u
#define RTC_WEEKDAY_THURSDAY 4u
#define RTC_BKP_DR1 1u

typedef struct {
    uint32_t PLLState;
    uint32_t PLLSource;
    uint32_t PLLMUL;
} RCC_PLLInitTypeDef;

typedef struct {
    uint32_t OscillatorType;
    uint32_t HSEState;
    uint32_t LSEState;
    uint32_t HSEPredivValue;
    RCC_PLLInitTypeDef PLL;
} RCC_OscInitTypeDef;

typedef struct {
    uint32_t ClockType;
    uint32_t SYSCLKSource;
    uint32_t AHBCLKDivider;
    uint32_t APB1CLKDivider;
    uint32_t APB2CLKDivider;
} RCC_ClkInitTypeDef;

typedef struct {
    uint32_t PeriphClockSelection;
    uint32_t RTCClockSelection;
} RCC_PeriphCLKInitTypeDef;

#define RCC_OSCILLATORTYPE_HSE 1u
#define RCC_OSCILLATORTYPE_LSE 2u
#define RCC_HSE_ON 1u
#define RCC_LSE_ON 1u
#define RCC_HSE_PREDIV_DIV1 0u
#define RCC_PLL_ON 1u
#define RCC_PLLSOURCE_HSE 0u
#define RCC_PLL_MUL9 9u
#define RCC_CLOCKTYPE_HCLK 1u
#define RCC_CLOCKTYPE_SYSCLK 2u
#define RCC_CLOCKTYPE_PCLK1 4u
#define RCC_CLOCKTYPE_PCLK2 8u
#define RCC_SYSCLKSOURCE_PLLCLK 2u
#define RCC_SYSCLK_DIV1 0u
#define RCC_HCLK_DIV2 2u
#define RCC_HCLK_DIV1 0u
#define FLASH_LATENCY_2 2u
#define RCC_PERIPHCLK_RTC 1u
#define RCC_RTCCLKSOURCE_LSE 1u
#define PWR_REGULATOR_VOLTAGE_SCALE1 1u
#define USART2_IRQn 38

#define __HAL_RCC_PWR_CLK_ENABLE() ((void)0)
#define __HAL_RCC_GPIOA_CLK_ENABLE() ((void)0)
#define __HAL_RCC_GPIOC_CLK_ENABLE() ((void)0)
#define __HAL_RCC_USART1_CLK_ENABLE() ((void)0)
#define __HAL_RCC_USART2_CLK_ENABLE() ((void)0)
#define __HAL_RCC_RTC_ENABLE() ((void)0)
#define __HAL_RCC_BKP_CLK_ENABLE() ((void)0)
#define __HAL_PWR_VOLTAGESCALING_CONFIG(x) ((void)(x))

HAL_StatusTypeDef HAL_Init(void);
uint32_t HAL_GetTick(void);
void HAL_IncTick(void);
HAL_StatusTypeDef HAL_RCC_OscConfig(RCC_OscInitTypeDef *osc);
HAL_StatusTypeDef HAL_RCC_ClockConfig(RCC_ClkInitTypeDef *clk, uint32_t latency);
HAL_StatusTypeDef HAL_RCCEx_PeriphCLKConfig(RCC_PeriphCLKInitTypeDef *periph);
void HAL_GPIO_Init(GPIO_TypeDef *port, GPIO_InitTypeDef *init);
void HAL_GPIO_WritePin(GPIO_TypeDef *port, uint16_t pin, uint32_t state);
void HAL_NVIC_SetPriority(int irqn, uint32_t preempt, uint32_t sub);
void HAL_NVIC_EnableIRQ(int irqn);
HAL_StatusTypeDef HAL_RTC_Init(RTC_HandleTypeDef *hrtc);
void HAL_PWR_EnableBkUpAccess(void);
uint32_t HAL_RTCEx_BKUPRead(RTC_HandleTypeDef *hrtc, uint32_t backup_register);
void HAL_RTCEx_BKUPWrite(RTC_HandleTypeDef *hrtc, uint32_t backup_register, uint32_t data);
HAL_StatusTypeDef HAL_RTC_SetTime(RTC_HandleTypeDef *hrtc, RTC_TimeTypeDef *time, uint32_t format);
HAL_StatusTypeDef HAL_RTC_SetDate(RTC_HandleTypeDef *hrtc, RTC_DateTypeDef *date, uint32_t format);
HAL_StatusTypeDef HAL_RTC_GetTime(RTC_HandleTypeDef *hrtc, RTC_TimeTypeDef *time, uint32_t format);
HAL_StatusTypeDef HAL_RTC_GetDate(RTC_HandleTypeDef *hrtc, RTC_DateTypeDef *date, uint32_t format);
HAL_StatusTypeDef HAL_UART_Init(UART_HandleTypeDef *huart);
HAL_StatusTypeDef HAL_UART_Receive_IT(UART_HandleTypeDef *huart, uint8_t *data, uint16_t size);
HAL_StatusTypeDef HAL_UART_Transmit(UART_HandleTypeDef *huart, uint8_t *data, uint16_t size, uint32_t timeout);
void HAL_UART_IRQHandler(UART_HandleTypeDef *huart);
void __disable_irq(void);

#endif /* STM32F1XX_HAL_STUB_H */
