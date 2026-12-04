#include <algorithm>
#include <array>
#include <cstdint>
#include <iostream>
#include <stdexcept>
#include <vector>

namespace {
struct KernelCall {
    std::uint32_t pc, id, a0, a1, a2, a3, t0;
};

KernelCall run_entry(std::vector<std::uint8_t>& memory) {
    std::array<std::uint32_t, 32> r{};
    const auto store_zero_quadword = [&](std::uint32_t address) {
        if (address % 16 != 0 || std::uint64_t(address) + 16 > memory.size())
            throw std::runtime_error("Invalid guest quadword store");
        std::fill_n(memory.begin() + address, 16, 0);
    };
#include "boot_entry.inc"
}
}

int main() {
    // Poison the mock RAM so the program's startup stores can be tested independently.
    constexpr std::size_t first_zero = 0x207380;
    constexpr std::size_t last_zero = 0x82f80f;
    std::vector<std::uint8_t> ram(last_zero + 2, 0xa5);
    const auto call = run_entry(ram);
    std::cout << std::hex << "Boot: guest kernel handoff at PC 0x" << call.pc
              << ", syscall 0x" << call.id << " (SetupThread)"
              << ", args " << call.a0 << ' ' << call.a1 << ' ' << call.a2
              << ' ' << call.a3 << ' ' << call.t0 << '\n';
    const bool ram_ok = ram[first_zero - 1] == 0xa5 && ram[last_zero + 1] == 0xa5 &&
        std::all_of(ram.begin() + first_zero, ram.begin() + last_zero + 1,
                    [](auto byte) { return byte == 0; });
    const bool handoff_ok = call.pc == 0x140060 && call.id == 0x3c &&
        call.a0 == 0x20e970 && call.a1 == 0xffffffff && call.a2 == 0x100000 &&
        call.a3 == 0x217a40 && call.t0 == 0x1400b0;
    if (!ram_ok || !handoff_ok) {
        std::cerr << "FAIL: startup did not initialize the expected RAM and arguments\n";
        return 1;
    }
    std::cout << std::dec << "Boot: verified " << last_zero - first_zero + 1
              << " initialized bytes. No guest kernel is provided by this executable.\n";
}
