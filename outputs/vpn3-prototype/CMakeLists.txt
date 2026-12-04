cmake_minimum_required(VERSION 3.21)
project(Vpn3Prototype LANGUAGES CXX)

find_package(Python3 REQUIRED COMPONENTS Interpreter)
set(VPN3_DONGLE "" CACHE FILEPATH "Path to your original VPN3 Ver.B PS2 dongle image")
if(NOT EXISTS "${VPN3_DONGLE}")
    message(FATAL_ERROR "Set VPN3_DONGLE to the path to your VPN3 Ver.B .ps2 file")
endif()

set(vpn3_scratch "${CMAKE_CURRENT_BINARY_DIR}/guest")
set(boot_include "${vpn3_scratch}/boot_entry.inc")
add_custom_command(
    OUTPUT "${boot_include}"
    BYPRODUCTS "${vpn3_scratch}/VPNGAME-VPN3.elf"
    COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/prepare_vpn3.py"
            --dongle "${VPN3_DONGLE}" --work-dir "${vpn3_scratch}"
    DEPENDS "${CMAKE_CURRENT_SOURCE_DIR}/prepare_vpn3.py" "${VPN3_DONGLE}"
    VERBATIM
)

add_executable(boot_probe boot_probe.cpp "${boot_include}")
target_compile_features(boot_probe PRIVATE cxx_std_20)
target_include_directories(boot_probe PRIVATE "${vpn3_scratch}")

add_executable(aim_probe aim_probe.cpp)
target_compile_features(aim_probe PRIVATE cxx_std_20)

enable_testing()
add_test(NAME boot_probe COMMAND boot_probe)
add_test(NAME aim_probe COMMAND aim_probe)
