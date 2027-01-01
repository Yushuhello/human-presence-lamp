// ld2410_calibrate.ino — LD2410C 底噪标定工具（ESP32-S3，临时直连雷达 UART）
//
// 用途：雷达放在完全静置、无任何运动物体的环境中，采集各距离门底噪能量，
//       自动生成/写入运动与静止灵敏度阈值（比底噪高 CAL_MARGIN，默认 8）。
//
// 临时接线（先断电再改线；标定完成后再恢复 STM32/JDY 接线）：
//   LD2410C UART_TX  → ESP32-S3 GPIO18 (UART1 RX)
//   LD2410C UART_RX  → ESP32-S3 GPIO17 (UART1 TX)
//   LD2410C VCC      → 5V（必须 5V，供电能力 >200mA）
//   LD2410C GND      → GND（共地）
//   LD2410C OUT      → 悬空
//   （JDY-29 的 GPIO17/18 两根线先拔掉，避免与雷达 TX 抢线；
//     LD2410C 的 TX/RX 从 STM32 PA3/PA2 上拔下，避免与 ESP32 抢线）
//
// 串口：COM6（CH343，115200，UART0 输出构建 USBMode=default,CDCOnBoot=default,UploadMode=default）
//
// 流程：
//   1) 查询雷达固件版本（0x00A0）
//   2) 优先尝试模块自带“自动底噪检测”（0x000B，需固件支持；10s 后开始、持续 CAL_SECONDS）
//      并轮询 0x001B 状态；成功后读回 0x0061 参数并打印各门灵敏度
//   3) 若模块不支持或未完成，则回退到“工程模式手动标定”：
//      0x0062 进入工程模式 → 采集 CAL_SECONDS 秒工程帧（每门运动/静止能量）→
//      按门计算 max/p95/mean，阈值 = clamp(max + CAL_MARGIN, 5, 95) →
//      0x0064 写入 9 个距离门灵敏度 → 0x0063 关闭工程模式 → 0x0061 读回校验
//   4) 打印可直接粘贴到 firmware/tx_stm32/radar_config.c 的阈值数组（供 STM32 上电写入）
//
// 注意：本工具只做标定与验证打印；标定值写入雷达后掉电保存，但 STM32 当前固件
//       上电仍会写入 radar_config.c 里的旧数组，因此标定后需要把下面打印出的数组
//       同步回 radar_config.c（或让 STM32 停止覆盖灵敏度），否则会被旧值覆盖。

#include <Arduino.h>

#ifndef CAL_SECONDS
#define CAL_SECONDS 30
#endif
#ifndef CAL_MARGIN
#define CAL_MARGIN 8
#endif

static const uint8_t RADAR_RX_PIN = 18;  // ESP32-S3 RX <- LD2410C UART_TX
static const uint8_t RADAR_TX_PIN = 17;  // ESP32-S3 TX -> LD2410C UART_RX
static const uint32_t RADAR_BAUD = 256000;
static const uint32_t ACK_TIMEOUT_MS = 2000;
static const uint8_t GATE_COUNT = 9;

static const uint8_t CMD_HDR[4] = {0xFD, 0xFC, 0xFB, 0xFA};
static const uint8_t CMD_FTR[4] = {0x04, 0x03, 0x02, 0x01};

struct AckResult {
  bool found = false;
  bool ok = false;
  uint16_t status = 0xFFFF;
  size_t len = 0;
  uint8_t payload[80];
};

struct GateStats {
  uint32_t n;
  uint8_t maxv;
  uint32_t sum;
  uint16_t hist[101];
};

static size_t buildCmd(uint8_t *out, size_t cap, uint16_t cmd, const uint8_t *val, uint16_t vlen) {
  const size_t total = 12u + (size_t)vlen;
  if (cap < total || (vlen > 0 && val == nullptr) || vlen > 240) return 0;
  const uint16_t plen = (uint16_t)(2u + vlen);
  out[0] = CMD_HDR[0]; out[1] = CMD_HDR[1]; out[2] = CMD_HDR[2]; out[3] = CMD_HDR[3];
  out[4] = (uint8_t)(plen & 0xFFu);
  out[5] = (uint8_t)(plen >> 8);
  out[6] = (uint8_t)(cmd & 0xFFu);
  out[7] = (uint8_t)(cmd >> 8);
  if (vlen > 0) memcpy(&out[8], val, vlen);
  memcpy(&out[8u + vlen], CMD_FTR, 4u);
  return total;
}

static bool waitAck(uint16_t cmd, uint32_t timeoutMs, AckResult &res) {
  uint8_t buf[1024];
  size_t len = 0;
  const uint32_t t0 = millis();
  while (millis() - t0 < timeoutMs) {
    while (Serial1.available()) {
      if (len >= sizeof(buf)) {
        memmove(buf, buf + 1, sizeof(buf) - 1);
        len--;
      }
      buf[len++] = (uint8_t)Serial1.read();
    }
    size_t pos = 0;
    while (pos + 4 <= len) {
      if (!(buf[pos] == CMD_HDR[0] && buf[pos + 1] == CMD_HDR[1] &&
            buf[pos + 2] == CMD_HDR[2] && buf[pos + 3] == CMD_HDR[3])) {
        pos++;
        continue;
      }
      if (pos + 6 > len) break;  // 需要更多字节
      const uint16_t plen = (uint16_t)buf[pos + 4] | ((uint16_t)buf[pos + 5] << 8);
      if (plen < 4 || plen > 300) { pos++; continue; }
      const size_t total = 6u + (size_t)plen + 4u;
      if (pos + total > len) break;  // 需要更多字节
      if (buf[pos + 6 + plen] == CMD_FTR[0] && buf[pos + 7 + plen] == CMD_FTR[1] &&
          buf[pos + 8 + plen] == CMD_FTR[2] && buf[pos + 9 + plen] == CMD_FTR[3]) {
        const uint8_t *p = &buf[pos + 6];
        if (p[0] == (uint8_t)(cmd & 0xFFu) && p[1] == (uint8_t)((cmd >> 8) | 0x01u)) {
          res.found = true;
          res.len = plen < sizeof(res.payload) ? plen : sizeof(res.payload);
          memcpy(res.payload, p, res.len);
          res.status = (uint16_t)res.payload[2] | ((uint16_t)res.payload[3] << 8);
          res.ok = (res.status == 0);
          return res.ok;
        }
      }
      pos++;
    }
    if (pos > 0) {
      memmove(buf, buf + pos, len - pos);
      len -= pos;
    }
  }
  return false;
}

static int printHexLines(const uint8_t *p, size_t n, const char *tag) {
  if (!p || n == 0) return 0;
  Serial.printf("%s(%u):", tag, (unsigned)n);
  for (size_t i = 0; i < n; i++) {
    if (i && (i % 24) == 0) Serial.print("\n  ");
    Serial.printf(" %02X", p[i]);
  }
  Serial.println();
  return 0;
}

static bool sendCommand(uint16_t cmd, const uint8_t *val, uint16_t vlen,
                        AckResult &res, const char *name, uint32_t timeoutMs = ACK_TIMEOUT_MS) {
  uint8_t frame[64];
  const size_t n = buildCmd(frame, sizeof(frame), cmd, val, vlen);
  if (n == 0) {
    Serial.printf("CMD %s(0x%04X): BUILD ERROR\n", name, cmd);
    return false;
  }
  while (Serial1.available()) Serial1.read();  // 丢弃旧残留
  Serial1.write(frame, n);
  Serial1.flush();
  const bool ok = waitAck(cmd, timeoutMs, res);
  if (ok) {
    Serial.printf("CMD %-12s(0x%04X): ACK OK\n", name, cmd);
  } else if (res.found) {
    Serial.printf("CMD %-12s(0x%04X): ACK FAIL status=%u\n", name, cmd, (unsigned)res.status);
    printHexLines(res.payload, res.len, "  resp");
  } else {
    Serial.printf("CMD %-12s(0x%04X): TIMEOUT\n", name, cmd);
  }
  return ok;
}

static bool enterConfig() {
  const uint8_t v[2] = {0x01, 0x00};
  AckResult r;
  if (!sendCommand(0x00FF, v, 2, r, "enter-config")) return false;
  delay(20);
  return true;
}

static bool exitConfig() {
  AckResult r;
  const bool ok = sendCommand(0x00FE, nullptr, 0, r, "exit-config");
  delay(20);
  return ok;
}

static void printVersion(const AckResult &r) {
  if (!r.ok || r.len < 12) {
    printHexLines(r.payload, r.len, "  version-resp");
    return;
  }
  const uint8_t *p = r.payload;
  const uint16_t fwType = (uint16_t)p[4] | ((uint16_t)p[5] << 8);
  const uint8_t minor = p[6];
  const uint8_t major = p[7];
  const uint32_t bugfix = (uint32_t)p[8] | ((uint32_t)p[9] << 8) |
                          ((uint32_t)p[10] << 16) | ((uint32_t)p[11] << 24);
  Serial.printf("[VER] firmware type=0x%04X version=V%u.%02u bugfix=0x%08lX\n",
                (unsigned)fwType, (unsigned)major, (unsigned)minor, (unsigned long)bugfix);
  printHexLines(p, r.len, "  resp");
}

static bool parseParams(const AckResult &r, uint8_t mov[GATE_COUNT], uint8_t stat[GATE_COUNT],
                        uint8_t *maxMoveGate, uint8_t *maxStillGate, uint16_t *noOneSec) {
  if (!r.ok || r.len < 28) {
    printHexLines(r.payload, r.len, "  params-resp");
    Serial.println("[PARAM] 读回参数失败或长度不足");
    return false;
  }
  const uint8_t *p = r.payload;
  if (p[4] != 0xAA) {
    Serial.println("[PARAM] 读回参数头不是 0xAA");
    printHexLines(p, r.len, "  resp");
    return false;
  }
  if (maxMoveGate) *maxMoveGate = p[6];
  if (maxStillGate) *maxStillGate = p[7];
  for (uint8_t g = 0; g < GATE_COUNT; g++) {
    mov[g] = p[8 + g];
    stat[g] = p[17 + g];
  }
  if (noOneSec) *noOneSec = (uint16_t)p[26] | ((uint16_t)p[27] << 8);
  return true;
}

static void printSensTable(const uint8_t mov[GATE_COUNT], const uint8_t stat[GATE_COUNT],
                           uint8_t maxMoveGate, uint8_t maxStillGate, uint16_t noOneSec) {
  Serial.printf("[SENS] maxMoveGate=%u maxStillGate=%u noOneDuration=%us\n",
                (unsigned)maxMoveGate, (unsigned)maxStillGate, (unsigned)noOneSec);
  for (uint8_t g = 0; g < GATE_COUNT; g++) {
    Serial.printf("  gate %u: motion=%3u static=%3u\n", (unsigned)g,
                  (unsigned)mov[g], (unsigned)stat[g]);
  }
}

static void printCArrays(const uint8_t mov[GATE_COUNT], const uint8_t stat[GATE_COUNT]) {
  Serial.println("==== CALIBRATION RESULT ====");
  Serial.print("motion_sens[9] = {");
  for (uint8_t g = 0; g < GATE_COUNT; g++) Serial.printf("%s%u", g ? ", " : "", (unsigned)mov[g]);
  Serial.println("};");
  Serial.print("static_sens[9] = {");
  for (uint8_t g = 0; g < GATE_COUNT; g++) Serial.printf("%s%u", g ? ", " : "", (unsigned)stat[g]);
  Serial.println("};");
  Serial.println("（把上面两行同步到 firmware/tx_stm32/radar_config.c 的 radar_motion_sens / radar_static_sens）");
}

static bool readBackParams(uint8_t mov[GATE_COUNT], uint8_t stat[GATE_COUNT],
                           uint8_t &maxMoveGate, uint8_t &maxStillGate, uint16_t &noOneSec) {
  AckResult r;
  const bool ok = sendCommand(0x0061, nullptr, 0, r, "read-params");
  if (!ok) return false;
  return parseParams(r, mov, stat, &maxMoveGate, &maxStillGate, &noOneSec);
}

// ---------------- 自动底噪检测（0x000B / 0x001B） ----------------
static bool tryAutoNoise(uint8_t calSeconds, uint8_t outMov[GATE_COUNT], uint8_t outStat[GATE_COUNT]) {
  AckResult r;
  if (!enterConfig()) return false;
  const uint8_t v[2] = {calSeconds, 0x00};
  const bool started = sendCommand(0x000B, v, 2, r, "noise-start");
  exitConfig();
  if (!started) {
    Serial.println("[AUTO] 模块未接受 0x000B 自动底噪检测（可能固件不支持）→ 转手动工程模式标定");
    return false;
  }
  Serial.printf("[AUTO] 自动底噪检测已启动：等待 10s 后开始，持续 %u s；请保持环境完全静止\n",
                (unsigned)calSeconds);
  const uint32_t waitMs = (10UL + (uint32_t)calSeconds + 5UL) * 1000UL;
  const uint32_t t0 = millis();
  uint32_t lastPrint = 0;
  while (millis() - t0 < waitMs) {
    while (Serial1.available()) Serial1.read();  // 丢弃检测过程帧
    const uint32_t el = millis() - t0;
    if (el - lastPrint >= 5000UL) {
      lastPrint = el;
      Serial.printf("[AUTO] 等待中 %lu/%lu s\n", (unsigned long)(el / 1000UL),
                    (unsigned long)(waitMs / 1000UL));
    }
    delay(5);
  }
  uint16_t st = 0xFFFF;
  for (uint8_t attempt = 0; attempt < 4; attempt++) {
    if (!enterConfig()) return false;
    AckResult q;
    const bool qok = sendCommand(0x001B, nullptr, 0, q, "noise-status");
    exitConfig();
    if (qok && q.len >= 6) st = (uint16_t)q.payload[4] | ((uint16_t)q.payload[5] << 8);
    Serial.printf("[AUTO] 状态查询 attempt=%u: %s status=%u (0=未运行,1=进行中,2=完成)\n",
                  (unsigned)(attempt + 1), qok ? "ACK" : "FAIL", (unsigned)st);
    if (st == 2) break;
    if (st == 0) break;
    delay(5000);
  }
  if (st != 2) {
    Serial.println("[AUTO] 自动底噪检测未成功完成 → 转手动工程模式标定");
    return false;
  }
  if (!enterConfig()) return false;
  uint8_t dummyM = 0, dummyS = 0;
  uint16_t dummyDur = 0;
  const bool rb = readBackParams(outMov, outStat, dummyM, dummyS, dummyDur);
  exitConfig();
  if (!rb) return false;
  printSensTable(outMov, outStat, dummyM, dummyS, dummyDur);
  return true;
}

// ---------------- 工程模式手动标定 ----------------
static GateStats movSt[GATE_COUNT];
static GateStats staSt[GATE_COUNT];

static void statsReset() {
  memset(movSt, 0, sizeof(movSt));
  memset(staSt, 0, sizeof(staSt));
}

static void statsAdd(GateStats &s, uint8_t v) {
  if (v > 100) v = 100;
  s.n++;
  s.sum += v;
  if (v > s.maxv) s.maxv = v;
  s.hist[v]++;
}

static uint8_t statsP95(const GateStats &s) {
  if (s.n == 0) return 0;
  const uint32_t target = max((uint32_t)1, (s.n * 95UL + 99UL) / 100UL);
  uint32_t cum = 0;
  for (uint16_t v = 0; v <= 100; v++) {
    cum += s.hist[v];
    if (cum >= target) return (uint8_t)v;
  }
  return 100;
}

static uint8_t makeThreshold(uint8_t maxNoise) {
  int t = (int)maxNoise + CAL_MARGIN;
  if (t < 5) t = 5;
  if (t > 95) t = 95;  // 100 会屏蔽该门；这里封顶 95
  return (uint8_t)t;
}

static bool manualCalibration(uint8_t calSeconds, uint8_t outMov[GATE_COUNT], uint8_t outStat[GATE_COUNT]) {
  AckResult r;
  if (!enterConfig()) return false;
  const bool engOn = sendCommand(0x0062, nullptr, 0, r, "eng-mode-on");
  exitConfig();
  if (!engOn) {
    Serial.println("[MANUAL] 开启工程模式失败，标定中止");
    return false;
  }
  Serial.printf("[MANUAL] 工程模式已开启，采集 %u s 各距离门能量；请保持环境完全静止\n",
                (unsigned)calSeconds);
  statsReset();
  uint32_t engFrames = 0;
  uint32_t nonZeroState = 0;
  uint8_t lastState = 0;
  const uint32_t t0 = millis();
  uint32_t lastPrint = 0;
  uint8_t sbuf[1024];
  size_t slen = 0;

  while (millis() - t0 < (uint32_t)calSeconds * 1000UL) {
    while (Serial1.available()) {
      if (slen >= sizeof(sbuf)) {
        memmove(sbuf, sbuf + 1, sizeof(sbuf) - 1);
        slen--;
      }
      sbuf[slen++] = (uint8_t)Serial1.read();
    }
    // 从 sbuf 解析雷达上报帧（仅处理完整帧；边角不完整留到下一轮）
    size_t pos = 0;
    while (pos + 4 <= slen) {
      if (!(sbuf[pos] == 0xF4 && sbuf[pos + 1] == 0xF3 &&
            sbuf[pos + 2] == 0xF2 && sbuf[pos + 3] == 0xF1)) {
        pos++;
        continue;
      }
      if (pos + 6 > slen) break;
      const uint16_t dlen = (uint16_t)sbuf[pos + 4] | ((uint16_t)sbuf[pos + 5] << 8);
      if (dlen > 400) { pos++; continue; }
      const size_t total = 6u + (size_t)dlen + 4u;
      if (pos + total > slen) break;
      if (sbuf[pos + 6 + dlen] == 0xF8 && sbuf[pos + 7 + dlen] == 0xF7 &&
          sbuf[pos + 8 + dlen] == 0xF6 && sbuf[pos + 9 + dlen] == 0xF5) {
        const uint8_t *p = &sbuf[pos + 6];
        if (dlen >= 33 && p[0] == 0x01 && p[1] == 0xAA &&
            p[dlen - 2] == 0x55 && p[dlen - 1] == 0x00) {
          engFrames++;
          lastState = p[2];
          if (lastState != 0) nonZeroState++;
          for (uint8_t g = 0; g < GATE_COUNT; g++) {
            statsAdd(movSt[g], p[13 + g]);
            statsAdd(staSt[g], p[22 + g]);
          }
        }
        pos += total;
      } else {
        pos++;
      }
    }
    if (pos > 0) {
      memmove(sbuf, sbuf + pos, slen - pos);
      slen -= pos;
    }
    const uint32_t el = millis() - t0;
    if (el - lastPrint >= 5000UL) {
      lastPrint = el;
      Serial.printf("[MANUAL] %lu/%u s engFrames=%lu state!=0=%lu lastState=%u maxMov=%u maxStatic=%u\n",
                    (unsigned long)(el / 1000UL), (unsigned)calSeconds,
                    (unsigned long)engFrames, (unsigned long)nonZeroState,
                    (unsigned)lastState,
                    (unsigned)(engFrames ? movSt[0].maxv : 0),
                    (unsigned)(engFrames ? staSt[0].maxv : 0));
    }
    delay(2);
  }
  Serial.printf("[MANUAL] 采集结束: engFrames=%lu state!=0 frames=%lu (%.1f%%)\n",
                (unsigned long)engFrames, (unsigned long)nonZeroState,
                engFrames ? 100.0 * (double)nonZeroState / (double)engFrames : 0.0);

  // 无论成败，先尝试关闭工程模式（失败稍后用配置命令再试）
  if (engFrames < 30) {
    Serial.println("[MANUAL] 工程帧不足（<30），可能是接线/波特率/雷达未输出工程模式；标定中止");
    if (enterConfig()) {
      sendCommand(0x0063, nullptr, 0, r, "eng-mode-off");
      exitConfig();
    }
    return false;
  }
  if (nonZeroState * 5 > engFrames) {
    Serial.println("[WARN] 采集期间 >20% 的帧 state!=0：环境可能不静（有人/风扇/窗帘晃动/误触发）；"
                   "请确认完全静置后重跑标定！");
  }

  uint8_t newMov[GATE_COUNT];
  uint8_t newStat[GATE_COUNT];
  Serial.println("[MANUAL] gate  motion: max / p95 / mean  -> sens | static: max / p95 / mean -> sens");
  for (uint8_t g = 0; g < GATE_COUNT; g++) {
    const uint8_t mMov = movSt[g].maxv;
    const uint8_t pMov = statsP95(movSt[g]);
    const uint8_t meanMov = movSt[g].n ? (uint8_t)((movSt[g].sum + movSt[g].n / 2) / movSt[g].n) : 0;
    const uint8_t mSta = staSt[g].maxv;
    const uint8_t pSta = statsP95(staSt[g]);
    const uint8_t meanSta = staSt[g].n ? (uint8_t)((staSt[g].sum + staSt[g].n / 2) / staSt[g].n) : 0;
    newMov[g] = makeThreshold(max(mMov, pMov));
    newStat[g] = makeThreshold(max(mSta, pSta));
    Serial.printf("  %u    %3u / %3u / %3u -> %3u   |   %3u / %3u / %3u -> %3u\n",
                  (unsigned)g, (unsigned)mMov, (unsigned)pMov, (unsigned)meanMov, (unsigned)newMov[g],
                  (unsigned)mSta, (unsigned)pSta, (unsigned)meanSta, (unsigned)newStat[g]);
  }

  // 写入 9 个门灵敏度（0x0064）+ 关闭工程模式（0x0063）
  if (!enterConfig()) return false;
  bool allWrites = true;
  for (uint8_t g = 0; g < GATE_COUNT; g++) {
    uint8_t v[18];
    memset(v, 0, sizeof(v));
    // 参数字 0x0000 距离门 = g
    v[0] = 0x00; v[1] = 0x00; v[2] = g; v[3] = 0x00; v[4] = 0x00; v[5] = 0x00;
    // 参数字 0x0001 运动灵敏度
    v[6] = 0x01; v[7] = 0x00; v[8] = newMov[g]; v[9] = 0x00; v[10] = 0x00; v[11] = 0x00;
    // 参数字 0x0002 静止灵敏度
    v[12] = 0x02; v[13] = 0x00; v[14] = newStat[g]; v[15] = 0x00; v[16] = 0x00; v[17] = 0x00;
    char nm[24];
    snprintf(nm, sizeof(nm), "set-gate%u", (unsigned)g);
    AckResult wr;
    if (!sendCommand(0x0064, v, 18, wr, nm)) allWrites = false;
  }
  AckResult offr;
  const bool engOff = sendCommand(0x0063, nullptr, 0, offr, "eng-mode-off");
  exitConfig();
  if (!engOff) {
    Serial.println("[WARN] 关闭工程模式失败；可对雷达断电重启恢复普通模式");
  }
  if (!allWrites) {
    Serial.println("[MANUAL] 部分距离门灵敏度写入失败，请检查日志");
    return false;
  }

  // 读回校验
  if (enterConfig()) {
    uint8_t maxM = 0, maxS = 0;
    uint16_t dur = 0;
    uint8_t rbMov[GATE_COUNT], rbStat[GATE_COUNT];
    const bool rb = readBackParams(rbMov, rbStat, maxM, maxS, dur);
    exitConfig();
    if (rb) {
      printSensTable(rbMov, rbStat, maxM, maxS, dur);
      memcpy(outMov, rbMov, GATE_COUNT);
      memcpy(outStat, rbStat, GATE_COUNT);
    } else {
      memcpy(outMov, newMov, GATE_COUNT);
      memcpy(outStat, newStat, GATE_COUNT);
      Serial.println("[WARN] 读回校验失败，以写入值为准");
    }
  } else {
    memcpy(outMov, newMov, GATE_COUNT);
    memcpy(outStat, newStat, GATE_COUNT);
  }
  return true;
}

// ---------------- 标定后普通帧监测 ----------------
static void monitorLoop() {
  uint8_t buf[512];
  size_t len = 0;
  uint32_t lastPrint = 0;
  uint32_t frames = 0;
  uint32_t lastState = 0;
  Serial.println("[MONITOR] 进入普通模式帧监测（每秒汇总一次；state: 0=无人,1=运动,2=静止,3=运动+静止）");
  while (true) {
    while (Serial1.available()) {
      if (len >= sizeof(buf)) {
        memmove(buf, buf + 1, sizeof(buf) - 1);
        len--;
      }
      buf[len++] = (uint8_t)Serial1.read();
    }
    size_t pos = 0;
    while (pos + 4 <= len) {
      if (!(buf[pos] == 0xF4 && buf[pos + 1] == 0xF3 &&
            buf[pos + 2] == 0xF2 && buf[pos + 3] == 0xF1)) { pos++; continue; }
      if (pos + 6 > len) break;
      const uint16_t dlen = (uint16_t)buf[pos + 4] | ((uint16_t)buf[pos + 5] << 8);
      if (dlen > 400) { pos++; continue; }
      const size_t total = 6u + (size_t)dlen + 4u;
      if (pos + total > len) break;
      if (buf[pos + 6 + dlen] == 0xF8 && buf[pos + 7 + dlen] == 0xF7 &&
          buf[pos + 8 + dlen] == 0xF6 && buf[pos + 9 + dlen] == 0xF5) {
        const uint8_t *p = &buf[pos + 6];
        if (dlen >= 13 && p[0] == 0x02 && p[1] == 0xAA &&
            p[11] == 0x55 && p[12] == 0x00) {
          const uint8_t state = p[2];
          const uint16_t distM = (uint16_t)p[3] | ((uint16_t)p[4] << 8);
          const uint8_t energyM = p[5];
          const uint16_t distS = (uint16_t)p[6] | ((uint16_t)p[7] << 8);
          const uint8_t energyS = p[8];
          const uint16_t detect = (uint16_t)p[9] | ((uint16_t)p[10] << 8);
          frames++;
          lastState = state;
          if (millis() - lastPrint >= 1000) {
            lastPrint = millis();
            Serial.printf("[MONITOR] frames/s~%lu state=%u motion=%ucm/%u static=%ucm/%u detect=%ucm\n",
                          (unsigned long)frames, (unsigned)state,
                          (unsigned)distM, (unsigned)energyM,
                          (unsigned)distS, (unsigned)energyS, (unsigned)detect);
            frames = 0;
          }
        }
        pos += total;
      } else {
        pos++;
      }
    }
    if (pos > 0) {
      memmove(buf, buf + pos, len - pos);
      len -= pos;
    }
    delay(2);
  }
}

void setup() {
  Serial.begin(115200);
  delay(1200);
  Serial1.begin(RADAR_BAUD, SERIAL_8N1, RADAR_RX_PIN, RADAR_TX_PIN);
  delay(300);

  Serial.println();
  Serial.println("==============================================================");
  Serial.println("LD2410C 底噪标定工具 (ESP32-S3 direct UART)");
  Serial.println("接线: 雷达TX->GPIO18, 雷达RX->GPIO17, VCC=5V, GND=GND, OUT悬空");
  Serial.println("请保证雷达处于完全静置、无运动物体的环境中（无人、无风扇、无窗帘晃动）");
  Serial.printf("标定参数: CAL_SECONDS=%u s, CAL_MARGIN=+%u（阈值=底噪最大能量+%u，clamp 5..95）\n",
                (unsigned)CAL_SECONDS, (unsigned)CAL_MARGIN, (unsigned)CAL_MARGIN);
  Serial.println("==============================================================");

  // 先确认能收到雷达字节（普通/工程帧均可）
  const uint32_t waitStart = millis();
  uint32_t bytesSeen = 0;
  while (millis() - waitStart < 3000UL) {
    if (Serial1.available()) {
      Serial1.read();
      bytesSeen++;
    }
    delay(2);
  }
  Serial.printf("[INIT] 3s 内收到雷达字节: %lu\n", (unsigned long)bytesSeen);
  if (bytesSeen == 0) {
    Serial.println("[WARN] 未收到雷达任何字节：检查 TX/RX 是否交叉（雷达TX→GPIO18，雷达RX→GPIO17）、"
                   "雷达 VCC=5V、GND 共地，以及是否已拔掉 STM32/JDY 的信号线");
  }

  // 1) 版本查询
  if (!enterConfig()) {
    Serial.println("[FATAL] 雷达进入配置模式失败（无 ACK）；请检查接线/供电/波特率后重启 ESP32 重试");
    while (true) {
      delay(1000);
      while (Serial1.available()) Serial1.read();
    }
  }
  AckResult vr;
  const bool vok = sendCommand(0x00A0, nullptr, 0, vr, "get-version");
  printVersion(vr);
  exitConfig();
  (void)vok;

  uint8_t mov[GATE_COUNT] = {0};
  uint8_t stat[GATE_COUNT] = {0};
  bool calibrated = false;

  // 2) 优先原厂自动底噪检测；失败则工程模式手动标定
  calibrated = tryAutoNoise(CAL_SECONDS, mov, stat);
  if (!calibrated) {
    Serial.println("[INFO] 开始手动工程模式底噪标定...");
    calibrated = manualCalibration(CAL_SECONDS, mov, stat);
  }

  if (calibrated) {
    Serial.println("[OK] 底噪标定完成并写入雷达（配置掉电保存）");
    printCArrays(mov, stat);
    Serial.println("[NEXT] 把上面两组数组同步到 STM32 radar_config.c 后再烧录 STM32，"
                   "避免 STM32 上电用旧灵敏度覆盖标定结果");
  } else {
    Serial.println("[FAIL] 底噪标定未完成；请查看前面日志，确认雷达工程/自动底噪功能与固件版本");
  }

  // 3) 标定后监测（可观察是否还会无人误触发）
  monitorLoop();
}

void loop() {
  // 所有工作都在 setup() 的 monitorLoop 内完成
  delay(1000);
}
