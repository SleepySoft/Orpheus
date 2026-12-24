#include "debug_host_replay.h"

#include <algorithm>
#include <cstring>
#include <set>
#include <stdexcept>

namespace orpheus {
namespace debug {
namespace {

void check(bool ok, const char* message) {
    if (!ok) throw std::invalid_argument(message);
}

bool cleared(Runtime& graph, const std::string& id, const char* key) {
    OrpheusValue v{};
    return graph.get_parameter(id, key, &v) == ORPHEUS_OK && v.type == ORPHEUS_VALUE_BOOL && !v.value.b;
}

const HostPortConfig& binding(const NodeConfig& node, bool input) {
    // host_tone 与 host_audio 输入态同形（in/tick、samples、ready、write），可作回放输入；
    // 正弦兜底没有 mode/valid 参数，且只能当输入，不能替代宿主输出端。
    const bool tone = node.component == "orpheus.builtin.host_tone";
    check((node.component == "orpheus.builtin.host_audio" || tone) && node.host_ports.size() == 1 &&
          (!tone || input) &&
          node.params.at("ready") == "false" && node.params.at("missing_blocks") == "0" &&
          (tone || (node.params.at("valid") == "false" &&
                    node.params.at("mode") == (input ? "0" : "1"))) &&
          node.input_ports == std::vector<std::string>{"in", "tick"} &&
          node.output_ports == std::vector<std::string>{"out"}, "宿主音频方向或端口不匹配");
    const auto& hp = node.host_ports.front();
    check(!hp.connected && hp.port == (input ? "in" : "out") && hp.slot == "samples" &&
          hp.status == (input ? "ready" : "valid") && hp.access == (input ? "write" : "read") &&
          hp.sample_format == "f32" && hp.frames == HostReplay::frames &&
          hp.channels && hp.channels <= 32 && node.params.at("channels") == std::to_string(hp.channels) &&
          node.output_port_channels.at("out") == hp.channels &&
          node.output_port_block_sizes.at("out") == hp.frames &&
          node.output_port_sample_formats.at("out") == "f32", "宿主端口已连接、形状或绑定不匹配");
    return hp;
}

} // namespace

void HostReplay::configure(const Plan& plan, Format& f) {
    const auto& t = plan.tasks.front();
    const auto& root = plan.entry_nodes.front();
    check(plan.flow_mode == "task_sequence" && !t.id.empty() && t.entry_nodes == plan.entry_nodes &&
          f.rate == rate && f.quantum == frames && t.schedule_tick == frames &&
          t.block_size == frames && t.sample_rate == rate && plan.control_links.empty(),
          "宿主回放要求单个 48 kHz、32 帧的 Task，暂不支持外部控制");
    task = t.id;
    const auto& clock = plan.node_configs.at(root);
    const auto& triggers = plan.call_graph.at(root);
    // 允许且仅允许一个同拍 FIFO；它先接单路音频写入，最后由根的纯触发读出。
    std::string fifo;
    for (const auto& item : plan.node_configs) {
        const auto& n = item.second;
        if (n.component != "orpheus.builtin.audio_reblock_fifo") continue;
        check(fifo.empty() && !item.first.empty() && n.params.at("channels") == "1" &&
              n.params.at("input_frames") == "32" && n.params.at("output_frames") == "32" &&
              n.params.at("capacity_frames") == "64" &&
              n.input_ports == std::vector<std::string>{"in", "tick"} &&
              n.output_ports == std::vector<std::string>{"out"} &&
              n.output_drive_ports.at("out") == 1 && n.output_port_channels.at("out") == 1 &&
              n.output_port_block_sizes.at("out") == frames && n.output_port_sample_formats.at("out") == "f32",
              "仅允许一个 1 路、32 进 32 出、容量 64 帧的同拍 FIFO");
        fifo = item.first;
    }
    check(clock.component == "orpheus.builtin.task_source" && clock.params.at("frequency_hz") == "1500" &&
          clock.output_drive_ports.at("out") == 1 && triggers.size() == (fifo.empty() ? 2u : 3u),
          "需要单个 1500 Hz 纯任务驱动源，直接触发两路宿主输入");

    // 按真实触发顺序确定录波通道，不取节点字典序，也不替换原图入口。
    if (!fifo.empty()) {
        const auto& read = triggers.back();
        check(read.node == fifo && read.input_port == 1 && read.output_port == 1 &&
              read.every == 1 && read.phase == 0, "FIFO 必须在两个宿主输入写完后由同一时钟触发");
    }
    for (size_t i = 0; i < 2; ++i) {
        const auto& edge = triggers[i];
        const auto& hp = binding(plan.node_configs.at(edge.node), true);
        check(edge.input_port == 1 && edge.output_port == 1 && f.inputs + hp.channels <= 32,
              "宿主输入触发或总通道数不满足回放要求");
        inputs.push_back({edge.node, f.inputs, hp.channels});
        f.inputs += hp.channels;
    }
    std::set<std::string> ids;
    uint32_t output_channels = 0;
    for (const auto& item : plan.node_configs) {
        const auto& node = item.second;
        ids.insert(item.first);
        check(node.task == task && node.sample_rate == rate && node.block_size == frames &&
              node.frames == frames && node.period == 1 && node.divisor == 1 && node.phase == 0 &&
              (!node.frame_step || node.frame_step == frames) && !node.frame_origin &&
              t.periods.at(item.first) == 1 && t.phases.at(item.first) == 0,
              "宿主回放只支持等速、同起点、逐拍执行");
        if (node.component == "orpheus.builtin.task_source")
            check(item.first == root, "不允许额外时钟");
        if (node.component != "orpheus.builtin.host_audio" ||
            item.first == inputs[0].node || item.first == inputs[1].node) continue;
        const auto& hp = binding(node, false);
        check(plan.call_graph.at(item.first).empty() && output_channels + hp.channels <= 32,
              "宿主输出必须是末端，总通道数不能超过 32");
        outputs.push_back({item.first, output_channels, hp.channels});
        output_channels += hp.channels;
    }
    for (const auto* list : {&plan.nodes, &plan.execution_order, &t.nodes, &t.execution_order})
        check(list->size() == ids.size() && std::set<std::string>(list->begin(), list->end()) == ids,
              "任务节点清单不完整");

    // 除验证过的 FIFO 读触发，仍只收一棵每节点一次的调用树。读触发不能替代实际写入。
    std::set<std::string> reached{root};
    std::map<std::pair<std::string, std::string>, uint32_t> audio;
    for (const auto& id : t.execution_order) {
        check(reached.count(id) != 0, "存在未驱动的回放支路");
        const auto& src = plan.node_configs.at(id);
        for (const auto& e : plan.call_graph.at(id)) {
            if (!fifo.empty() && id == root && e.node == fifo) continue;
            check(e.every == 1 && e.phase == 0 && reached.insert(e.node).second,
                  "禁止重复驱动、回环或跳拍");
            if (id == root) continue;
            const auto& dst = plan.node_configs.at(e.node);
            const auto& port = dst.input_ports.at(e.input_port);
            check(dst.input_is_audio.at(e.input_port) && e.output_port == 1 &&
                  src.output_drive_ports.at("out") == 1, "回放要求单一同步音频驱动");
            if (!fifo.empty() && e.node == fifo)
                check(e.input_port == 0 && src.output_port_channels.at("out") == 1,
                      "FIFO 需要唯一单声道音频写入");
            audio[{id + ":out", e.node + ":" + port}] = src.output_port_channels.at("out");
        }
    }
    for (const auto& edge : plan.connections) {
        const auto& buf = plan.buffers.at(edge.buffer);
        const auto expected = audio.find({edge.from, edge.to});
        check(expected != audio.end() && expected->second == buf.channels && buf.sample_format == "f32" &&
              buf.frame_count == frames && !buf.rate_bridge && !buf.task_bridge && !buf.initially_empty &&
              buf.channels && buf.channels <= 64, "回放不接受变速、额外或缺少的数据边");
        audio.erase(expected);
        for (const auto& p : outputs)
            if (edge.to == p.node + ":in") check(buf.channels == p.channels, "宿主输出通道数冲突");
    }
    check(audio.empty(), "缺少调用对应的音频输入");
    // 复用录波存储，但不启用真实交接队列或播放路径。
    f.period = frames;
    f.depth = 1;
}

void HostReplay::generate(Handoff& io) const {
    const auto& f = io.format;
    std::vector<float> block(size_t(frames) * f.inputs);
    io.pause(0);
    for (uint64_t first = 0; first < f.capacity; first += frames) {
        for (uint32_t n = 0; n < frames; ++n)
            for (uint32_t c = 0; c < f.inputs; ++c)
                block[n * f.inputs + c] = float(int((first + n + 17 * c) % 1024) - 512) / 1024.0f;
        io.recorder->write(first, block.data(), frames);
    }
    io.recorder->finish();
    io.received.store(f.capacity);
}

int HostReplay::submit(Runtime& graph, const std::vector<float>& block, std::vector<float>& scratch) const {
    const uint32_t stride = inputs[0].channels + inputs[1].channels;
    if (block.size() != frames * stride || scratch.size() < block.size()) return ORPHEUS_ERR_INVALID_ARG;
    // 两路均完整、均无旧块且上拍输出已读走，才允许第一次写。预检不替代 Runtime 最终权限检查。
    for (const auto& p : outputs) if (!cleared(graph, p.node, "valid")) return ORPHEUS_ERR_PROCESSING;
    for (const auto& p : inputs) {
        if (!cleared(graph, p.node, "ready")) return ORPHEUS_ERR_PROCESSING;
        float* out = scratch.data() + p.offset * frames;
        for (uint32_t n = 0; n < frames; ++n)
            std::copy_n(block.data() + n * stride + p.offset, p.channels, out + n * p.channels);
    }
    for (const auto& p : inputs) {
        const int rc = graph.submit_audio(p.node, "in", scratch.data() + p.offset * frames, p.channels * frames);
        if (rc != ORPHEUS_OK) return rc; // 宿主将永久锁住旧段；不能回滚后假装为原子成功。
    }
    return ORPHEUS_OK;
}

int HostReplay::collect(Runtime& graph, std::vector<float>& scratch, uint32_t& hash) const {
    for (const auto& p : inputs) if (!cleared(graph, p.node, "ready")) return ORPHEUS_ERR_PROCESSING;
    for (const auto& p : outputs) {
        const size_t count = p.channels * frames;
        if (count > scratch.size()) return ORPHEUS_ERR_INVALID_ARG;
        const int rc = graph.read_audio(p.node, "out", scratch.data(), count);
        if (rc != ORPHEUS_OK) return rc;
        // 按拍、节点 ID 升序、帧、通道累积小端 f32 的 FNV-1a。只供离线全量比对，不用截断的预览。
        for (size_t i = 0; i < count; ++i) {
            uint32_t bits;
            std::memcpy(&bits, &scratch[i], sizeof(bits));
            for (unsigned shift = 0; shift < 32; shift += 8)
                hash = (hash ^ ((bits >> shift) & 255u)) * 16777619u;
        }
    }
    return ORPHEUS_OK;
}

} // namespace debug
} // namespace orpheus
