#ifndef ORPHEUS_ABI_H
#define ORPHEUS_ABI_H

#ifdef __cplusplus
extern "C" {
#endif

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

/* ABI 版本
   v2: 资源槽注册（register_slots）+ 实例内存块下发（OrpheusConfig.state_block）。
   v3: 接口表尾部追加统一 hook（外部注册 hook 优先于组件 hook）。
    v4: OrpheusProcessContext 尾部追加绝对帧时间线（frame_index/epoch/flags）。
   v6: 组件显式续接下游（continuation），不再由宿主遍历节点调用。
   v7: 接口级 emit、借用 Delivery 与处理入口身份。
   组件接口表尾部追加字段，旧 DLL 由 Runtime 按版本号规避访问。 */
#define ORPHEUS_ABI_VERSION 7

/* 平台导出宏 */
#ifndef ORPHEUS_API
  #if defined(_WIN32)
    #ifdef ORPHEUS_BUILDING_COMPONENT
      #define ORPHEUS_API __declspec(dllexport)
    #else
      #define ORPHEUS_API __declspec(dllimport)
    #endif
  #else
    #define ORPHEUS_API __attribute__((visibility("default")))
  #endif
#endif

/* 错误码 */
typedef enum {
    ORPHEUS_OK = 0,
    ORPHEUS_ERR_INVALID_ARG = -1,
    ORPHEUS_ERR_UNSUPPORTED = -2,
    ORPHEUS_ERR_OUT_OF_MEMORY = -3,
    ORPHEUS_ERR_ABI_MISMATCH = -4,
    ORPHEUS_ERR_PROCESSING = -5,
    ORPHEUS_ERR_NOT_FOUND = -6
} OrpheusResult;

/* 值类型 */
typedef enum {
    ORPHEUS_VALUE_FLOAT = 0,
    ORPHEUS_VALUE_INT = 1,
    ORPHEUS_VALUE_BOOL = 2,
    ORPHEUS_VALUE_STRING = 3,
    ORPHEUS_VALUE_BULK_REF = 4  /* 引用 Bulk 数据区 */
} OrpheusValueType;

typedef struct {
    OrpheusValueType type;
    union {
        float f32;
        int32_t i32;
        bool b;
        const char* str;
        uint32_t bulk_id;
    } value;
} OrpheusValue;

/* 端口方向 */
typedef enum {
    ORPHEUS_PORT_INPUT = 0,
    ORPHEUS_PORT_OUTPUT = 1
} OrpheusPortDirection;

/* 端口类型 */
typedef enum {
    ORPHEUS_PORT_AUDIO = 0,
    ORPHEUS_PORT_CONTROL = 1,
    ORPHEUS_PORT_BULK = 2,
    ORPHEUS_PORT_DEBUG = 3,
    ORPHEUS_PORT_TRIGGER = 4
} OrpheusPortType;

/* 采样格式 */
typedef enum {
    ORPHEUS_FORMAT_F32 = 0,
    ORPHEUS_FORMAT_I16 = 1,
    ORPHEUS_FORMAT_I24 = 2,
    ORPHEUS_FORMAT_I32 = 3
} OrpheusSampleFormat;

/* 端口描述符 */
typedef struct {
    const char* id;
    OrpheusPortDirection direction;
    OrpheusPortType type;
    OrpheusSampleFormat sample_format;
    uint32_t channels;     /* 0 表示由参数决定（构建时解析） */
    uint32_t sample_rate;  /* 0 表示继承 Task 采样率 */
    uint32_t block_size;   /* 0 表示继承 Task 块长度 */
    bool is_variable;      /* true 表示该端口签名由参数决定 */
    const char* channels_param; /* 若 is_variable，指向参数 id */
} OrpheusPort;

/* 参数更新策略 */
typedef enum {
    ORPHEUS_UPDATE_IMMEDIATE = 0,
    ORPHEUS_UPDATE_BLOCK_BOUNDARY = 1,
    ORPHEUS_UPDATE_SMOOTHED = 2,
    ORPHEUS_UPDATE_TRANSACTIONAL = 3,
    ORPHEUS_UPDATE_RESTART_REQUIRED = 4
} OrpheusUpdatePolicy;

/* 资源槽类别（v2）：组件向 Runtime 注册的可寻址数据项 */
typedef enum {
    ORPHEUS_SLOT_SETTING = 0,  /* 调音参数，可读写 */
    ORPHEUS_SLOT_COMMAND = 1,  /* 一次性命令，只写 + 确认 */
    ORPHEUS_SLOT_BULK    = 2,  /* 大块数据（双 bank） */
    ORPHEUS_SLOT_PROBE   = 3,  /* 探针：组件写 / Runtime 读 */
    ORPHEUS_SLOT_STATE   = 4   /* 内部状态，调试只读 */
} OrpheusSlotKind;

/* 槽标志位 */
#define ORPHEUS_SLOT_PERSISTENT        (1u << 0)
#define ORPHEUS_SLOT_READBACK          (1u << 1)
/* 仅置此位的组件提供末尾的 bind_tune，旧组件无需重编。 */
#define ORPHEUS_SLOT_TUNE (1u << 8)
#define ORPHEUS_SLOT_TUNING_CONDITIONAL (1u << 5) /* registered tuning-replay condition evaluated at prepare */
#define ORPHEUS_SLOT_TUNING_INACTIVE    (1u << 6) /* condition false; excludes only tuning replay */
#define ORPHEUS_SLOT_TUNING_HOT_BULK    (1u << 7) /* explicit online numeric BULK declaration, independent of persistence */
#define ORPHEUS_SLOT_AFFECTS_SIGNATURE (1u << 2)
#define ORPHEUS_SLOT_DIRECT_WRITE      (1u << 3)  /* 存储值即语义值，允许 Runtime 直写（无副作用重算） */
#define ORPHEUS_SLOT_DOUBLE_BUFFERED   (1u << 4)  /* BULK 槽双 bank：写影子、块边界提交（可选，工程可关） */

/* 槽 ID：64 位，version|core|kind|type|instance|slot（见 docs/design_registry.md） */
typedef uint64_t OrpheusSlotId;
#define ORPHEUS_SLOT_ID_INVALID ((OrpheusSlotId)UINT64_MAX)

/* 数据 ID：32 位，单 ID 寻址（不拆读写，方向只在接口）。
   bits31..28 = 用途（purpose，按使用频率排序，RTC 最高），bits23..16 = module id，bits15..0 = 槽序号。
   形式（form：标量/bulk/模块包）是独立维度，不进 ID 位，由 ID map 的 form/count/byte_size 描述：
   TUNE 常以 bulk 形式出现（一个子模块所有滤波器参数 = 一块连续内存，FORM_MODULE）。 */
typedef enum {
    ORPHEUS_ID_RTC = 0x0,         /* 实时控制（音量/fade/balance 等实时参数 + 一次性命令 + 实时信号输入）——最高频 */
    ORPHEUS_ID_TUNE = 0x1,        /* 调音/配置（滤波器参数、系数、EQ；常为 bulk 包） */
    ORPHEUS_ID_PROBE = 0x2,       /* 探针（只读） */
    ORPHEUS_ID_STATE = 0x3,       /* 内部状态（只读调试） */
    ORPHEUS_ID_CUSTOM = 0x4,      /* 用户自定义类：可自行分配该类 ID 空间 */
    ORPHEUS_ID_RESERVED_5 = 0x5,
    ORPHEUS_ID_RESERVED_6 = 0x6,
    ORPHEUS_ID_RESERVED_7 = 0x7,
    ORPHEUS_ID_RESERVED_8 = 0x8,
    ORPHEUS_ID_RESERVED_9 = 0x9,
    ORPHEUS_ID_RESERVED_A = 0xA,
    ORPHEUS_ID_RESERVED_B = 0xB,
    ORPHEUS_ID_RESERVED_C = 0xC,
    ORPHEUS_ID_RESERVED_D = 0xD,
    ORPHEUS_ID_RESERVED_E = 0xE,
    ORPHEUS_ID_RESERVED_F = 0xF
} OrpheusIdKind;

/* 形式（form）：数据的存在/传输形态，与用途（kind）正交。 */
typedef enum {
    ORPHEUS_FORM_SCALAR = 0,  /* 单个值（float/int/bool/string） */
    ORPHEUS_FORM_BULK = 1,    /* 连续数组/大块（系数、查表、波形）；CHAR_COUNT = count×sizeof(type) */
    ORPHEUS_FORM_MODULE = 2   /* 子模块整块连续内存（调音包：一个模块所有滤波器参数） */
} OrpheusDataForm;

#define ORPHEUS_ID_CMD ORPHEUS_ID_RTC  /* 旧名兼容：命令属于 RTC 实时控制类 */

#define ORPHEUS_ID_MAKE(kind_, module_id_, slot_) \
    ((((uint32_t)(kind_)) << 28) | (((uint32_t)(module_id_)) << 16) | ((uint32_t)(slot_)))
#define ORPHEUS_ID_KIND(id_) ((((uint32_t)(id_)) >> 28) & 0xFu)
#define ORPHEUS_ID_MODULE(id_) ((((uint32_t)(id_)) >> 16) & 0xFFu)
#define ORPHEUS_ID_SLOT(id_) (((uint32_t)(id_)) & 0xFFFFu)
#define ORPHEUS_ID_SLOT_MODULE 0xFFFFu  /* 模块包条目占用的槽号（不与数据点槽冲突） */

/* resolve(id)：内存透明的完整描述（Runtime 接口，供控制/调试查询 ID 对应的内存）。 */
typedef struct {
    uint32_t id;
    uint32_t kind;      /* OrpheusIdKind（用途） */
    uint32_t form;      /* OrpheusDataForm（形式：标量/bulk/模块包） */
    uint32_t type;      /* OrpheusValueType */
    uint32_t count;
    size_t byte_size;   /* count × sizeof(type)（模块包=整块字节数） */
    uint32_t module_id;
    uint32_t slot;
    void* base;         /* 实例状态块基址 + 槽偏移（可寻址）；模块包未连续分配时为 NULL */
    size_t offset;      /* 槽在状态块内的偏移（模块包=0） */
    const char* node;   /* 节点路径（模块包为空串） */
    const char* key;    /* 槽 key（参数 id；模块包为空串） */
    const char* name;   /* 中文显示名（模块包=模块路径） */
} OrpheusResolvedData;

/* 二进制消息协议：CALL / RESPONSE / NOTIFICATION。
   方向：runtime 向外；Response = 同步返回（所有 CALL 都有 RESPONSE）；
   Notification = 异步结果/事件推送，无返回。call_id 为调用方自选不透明令牌。 */
typedef enum {
    ORPHEUS_MSG_CALL = 0,
    ORPHEUS_MSG_RESPONSE = 1,
    ORPHEUS_MSG_NOTIFICATION = 2
} OrpheusMsgType;

#define ORPHEUS_MSG_FLAG_ERROR (1u << 3)  /* 4 位 flags 窗口的 bit3 = 头 bits 的 bit29（错误） */
#define ORPHEUS_MSG_FLAG_FRAGMENT (1u << 0)

typedef struct {
    uint32_t route_id;
    uint32_t bits;  /* msg_type(2)<<30 | flags(4)<<26 | call_id(16)<<10 | payload_words(10) */
} OrpheusMessageHeader;

#define ORPHEUS_MSG_TYPE(h)       (((h)->bits >> 30) & 0x3u)
#define ORPHEUS_MSG_FLAGS(h)      (((h)->bits >> 26) & 0xFu)
#define ORPHEUS_MSG_CALL_ID(h)    (((h)->bits >> 10) & 0xFFFFu)
#define ORPHEUS_MSG_MAX_PAYLOAD_WORDS 0x3FFu
#define ORPHEUS_MSG_PAYLOAD_WORDS(h) ((h)->bits & ORPHEUS_MSG_MAX_PAYLOAD_WORDS)
#define ORPHEUS_MSG_MAKE(type_, flags_, call_id_, words_) \
    ((((uint32_t)(type_)) << 30) | (((uint32_t)(flags_)) << 26) | \
     (((uint32_t)(call_id_)) << 10) | ((uint32_t)(words_)))

/* 二进制消息负载（4 字节对齐；hook 读写均用此结构，len 为字节数）。 */
typedef struct {
    const void* data;
    uint32_t len;
} OrpheusBlob;

/* 统一 hook：kind = 运行时确定语义，hook = 扩展缝（外部注册优先），CUSTOM = 用户自处理。 */
typedef enum {
    ORPHEUS_EVENT_RTC_WRITE = 0,
    ORPHEUS_EVENT_RTC_READ = 1,
    ORPHEUS_EVENT_TUNE_WRITE = 2,
    ORPHEUS_EVENT_TUNE_READ = 3,
    ORPHEUS_EVENT_PROBE_READ = 4,
    ORPHEUS_EVENT_STATE_READ = 5,
    ORPHEUS_EVENT_CUSTOM = 6,
    ORPHEUS_EVENT_BRIDGE_STATS = 7
} OrpheusEvent;

/* 宿主向异步桥交付内部水位快照，不经过外部只读探针的 setter。 */
typedef struct {
    int32_t level_frames;
    int32_t underruns;
    int32_t overruns;
} OrpheusTaskBridgeStats;

#define ORPHEUS_HOOK_CONTINUE 0   /* 未处理，继续默认语义 */
#define ORPHEUS_HOOK_HANDLED 1    /* 已处理，跳过默认语义 */
#define ORPHEUS_HOOK_ERROR (-1)

typedef int (*OrpheusHookFn)(void* ctx, uint32_t id, uint32_t event,
                             const OrpheusBlob* req, OrpheusBlob* resp);

/* 消息负载访问：payload 按 4 字节对齐；读/写标量槽的便捷宏。 */
#define ORPHEUS_MSG_PAYLOAD(msg) ((const void*)((const uint8_t*)(msg) + sizeof(OrpheusMessageHeader)))

/* 槽描述：组件在 register_slots 中逐项提供 */
typedef struct {
    OrpheusSlotKind kind;
    const char* key;             /* 稳定逻辑键，与 manifest 参数/探针 id 对齐 */
    const char* name;            /* 显示名（中文优先） */
    OrpheusValueType type;
    size_t offset;               /* 相对实例状态块基址的偏移 */
    size_t size;                 /* 元素字节数 */
    uint32_t count;              /* 数组长度，1 = 标量 */
    float min_f32;
    float max_f32;
    int32_t min_i32;
    int32_t max_i32;
    const char* unit;
    OrpheusUpdatePolicy update_policy;
    uint32_t flags;
    void (*bind_tune)(void* state, void* address); /* 初始化时绑定一次，读写不回调 */
} OrpheusSlotInfo;

/* 注册器：Runtime 提供给组件的注册接口 */
typedef struct OrpheusRegistry {
    void* ctx;  /* 注册上下文（Runtime 传入，指向实例槽表） */
    OrpheusSlotId (*add)(void* ctx, const OrpheusSlotInfo* info);
    int (*update)(void* ctx, OrpheusSlotId id, const OrpheusSlotInfo* info);
} OrpheusRegistry;

/* 一行注册宏：偏移由宏从基址自动计算 */
#define ORPHEUS_REG_SLOT(reg, base, member, kind_, key_, name_, type_, ...) \
    (reg)->add((reg)->ctx, &(OrpheusSlotInfo){ .kind=(kind_), .key=(key_), .name=(name_), \
        .type=(type_), \
        .offset=(size_t)((char*)&((base)->member) - (char*)(base)), \
        .size=sizeof((base)->member), .count=1, __VA_ARGS__ })

/* 数组槽注册宏：count 为元素个数，size 取单个元素大小 */
#define ORPHEUS_REG_ARRAY(reg, base, member, n, kind_, key_, name_, type_, ...) \
    (reg)->add((reg)->ctx, &(OrpheusSlotInfo){ .kind=(kind_), .key=(key_), .name=(name_), \
        .type=(type_), \
        .offset=(size_t)((char*)&((base)->member) - (char*)(base)), \
        .size=sizeof(((base)->member)[0]), .count=(n), __VA_ARGS__ })

/* 参数描述符 */
typedef struct {
    const char* id;
    const char* name;
    OrpheusValueType type;
    OrpheusValue default_value;
    float min_f32;
    float max_f32;
    int32_t min_i32;
    int32_t max_i32;
    const char* unit;
    OrpheusUpdatePolicy update_policy;
    bool readback;
    bool persistent;
    bool affects_signature; /* 改变此参数是否需要重新编译执行计划 */
} OrpheusParameter;

/* 组件描述符 */
typedef struct {
    const char* id;
    const char* version;
    uint32_t abi_version;
    const OrpheusPort* ports;
    uint32_t port_count;
    const OrpheusParameter* params;
    uint32_t param_count;
    size_t state_size;
    size_t scratch_size;
    size_t alignment;
    uint32_t latency_samples;
    bool realtime_safe;
    bool supports_inplace;
} OrpheusComponentDescriptor;

/* Buffer 描述（运行时传入） */
typedef struct {
    void* data;
    OrpheusSampleFormat format;
    uint32_t channels;
    uint32_t frame_capacity; /* 最大可容纳帧数 */
    uint32_t frame_count;    /* 当前有效帧数 */
    bool interleaved;        /* true: 交错布局；false: 平面布局 */
} OrpheusBuffer;

/* 同步交付的借用视图；帧范围只由 buffer 描述，时间属于本次出口交付。 */
typedef struct {
    const OrpheusBuffer* buffer;
    uint64_t frame_index;
    uint64_t epoch;
    uint32_t timeline_flags;
} OrpheusDelivery;

/* 处理上下文 */
typedef enum {
    ORPHEUS_TIMELINE_NONE = 0,
    ORPHEUS_TIMELINE_DISCONTINUITY = 1u << 0,
    ORPHEUS_TIMELINE_EOS = 1u << 1,
    ORPHEUS_TIMELINE_CONCEALED = 1u << 2,
    ORPHEUS_TIMELINE_DROPPED = 1u << 3
} OrpheusTimelineFlags;

typedef struct {
    void* user;
    int (*call)(void* user, uint32_t branch);
    uint32_t count;
    int (*emit)(void* user, uint32_t output_port, const OrpheusDelivery* delivery);
} OrpheusContinuation;

typedef struct {
    void* state;
    const OrpheusBuffer* const* inputs;
    OrpheusBuffer** outputs;
    uint32_t input_count;
    uint32_t output_count;
    uint32_t frame_count;
    double sample_rate;      /* v5：Hz，支持有理SRC产生的非整数采样率 */
    void* scratch;
    size_t scratch_size;
    double timestamp;        /* 秒 = frame_index / sample_rate（兼容字段） */
    uint64_t frame_index;    /* 本块首帧在所属时间线的绝对位置 */
    uint64_t epoch;          /* reset/seek/restart 后递增；0 表示未提供 */
    uint32_t valid_frames;   /* 本块有效帧数；通常等于 frame_count */
    uint32_t timeline_flags; /* OrpheusTimelineFlags 位图 */
    const OrpheusContinuation* continuation; /* v6：仅在本次 process 调用内有效 */
    uint32_t trigger_input; /* v7：本次交付的输入槽；Task 根为 UINT32_MAX */
    const OrpheusDelivery* delivery; /* v7：仅在当前同步调用内有效 */
} OrpheusProcessContext;

static inline int orpheus_emit(const OrpheusProcessContext* ctx, uint32_t output_port,
                              const OrpheusDelivery* delivery) {
    if (!ctx || !delivery || output_port == 0 || output_port == UINT32_MAX)
        return ORPHEUS_ERR_INVALID_ARG;
    if (delivery->buffer &&
        (delivery->buffer->frame_count > delivery->buffer->frame_capacity ||
         (delivery->buffer->frame_count && !delivery->buffer->data)))
        return ORPHEUS_ERR_INVALID_ARG;
    if (!ctx->continuation) return ORPHEUS_OK;
    if (!ctx->continuation->emit) return ORPHEUS_ERR_UNSUPPORTED;
    return ctx->continuation->emit(ctx->continuation->user, output_port, delivery);
}

/* 不调用即停止传播；无宿主续接的组件单元测试仍可独立运行。 */
static inline int orpheus_process_next(const OrpheusProcessContext* ctx) {
    if (!ctx) return ORPHEUS_ERR_INVALID_ARG;
    if (ctx->continuation && !ctx->continuation->call) return ORPHEUS_ERR_INVALID_ARG;
    return ctx->continuation
        ? ctx->continuation->call(ctx->continuation->user, UINT32_MAX) : ORPHEUS_OK;
}

static inline int orpheus_process_branch(const OrpheusProcessContext* ctx, uint32_t branch) {
    if (!ctx || !ctx->continuation || !ctx->continuation->call ||
        branch >= ctx->continuation->count)
        return ORPHEUS_ERR_INVALID_ARG;
    return ctx->continuation->call(ctx->continuation->user, branch);
}

/* 配置上下文（prepare 时传入） */
typedef struct {
    double sample_rate;      /* v5：Hz，与处理上下文一致 */
    uint32_t block_size;
    uint32_t channels;       /* 主通道数，可变端口可覆盖 */
    const char** param_ids;       /* 参数 ID 数组，与 param_values 一一对应 */
    const OrpheusValue* param_values;
    uint32_t param_count;
    void* state_block;       /* v2：统一内存拼接下本实例的连续内存块基址（组件自行布局） */
} OrpheusConfig;

/* 组件接口函数表 */
typedef struct {
    /* 元数据 */
    const OrpheusComponentDescriptor* (*get_descriptor)(void);

    /* 实例创建/销毁 */
    int (*create)(void** state, const OrpheusConfig* config);
    int (*destroy)(void* state);

    /* 准备/重置 */
    int (*prepare)(void* state, const OrpheusConfig* config);
    int (*reset)(void* state);

    /* 实时处理 */
    int (*process)(void* state, const OrpheusProcessContext* ctx);

    /* 参数访问 */
    int (*set_parameter)(void* state, const char* param_id, const OrpheusValue* value);
    int (*get_parameter)(void* state, const char* param_id, OrpheusValue* value);

    /* 调试：获取内部状态（可选） */
    int (*get_state_value)(void* state, const char* key, OrpheusValue* value);

    /* v2：主动注册资源槽（地址/类型/说明）。实现后 Runtime 直接读写槽内存，
       set/get_parameter 退化为兜底。旧 DLL 该字段为 NULL（且 abi_version=1）。 */
    int (*register_slots)(void* state, const OrpheusRegistry* reg);

    /* v2.2 统一 hook：外部注册 hook 优先，其次组件自带 hook，最后默认语义。
       req/resp 为二进制 payload（OrpheusBlob）；resp=NULL 表示 notification。 */
    int (*hook)(void* state, uint32_t id, uint32_t event,
                const OrpheusBlob* req, OrpheusBlob* resp);
} OrpheusComponentInterface;

/* 组件唯一导出入口 */
typedef const OrpheusComponentInterface* (*OrpheusGetInterfaceFn)(void);

ORPHEUS_API const OrpheusComponentInterface* orpheus_get_interface(void);

#ifdef __cplusplus
}
#endif

#endif /* ORPHEUS_ABI_H */
