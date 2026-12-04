#include "aim.h"
#include <iostream>

int main() {
    const auto verify = [](bool condition, const char* message) {
        if (!condition)
            std::cerr << "FAIL: " << message << '\n';
        return condition;
    };
    bool ok = true;
    const vpn3::GunCalibration calibration{{
        {32500, 29000}, {10000, 48000}, {54000, 47500},
        {54800, 13100}, {11000, 13500}, {32100, 47800},
        {54500, 28500}, {33000, 13300}, {10500, 29500},
    }};
    const vpn3::Viewport game{0.0, 0.0, 640.0, 448.0};
    const auto calibrated = [&](double x, double y) {
        return vpn3::apply_calibration(vpn3::sample_aim({x, y}, {1.0, 1.0}, game), calibration);
    };
    const auto calibrated_middle = calibrated(320.0, 224.0);
    ok &= verify(calibrated_middle.camera_x == 32500u && calibrated_middle.camera_y == 29000u,
                 "calibrated center uses the cabinet's measured center");
    const auto calibrated_top_left = calibrated(90.0, 84.0);
    const auto calibrated_bottom_right = calibrated(550.0, 364.0);
    ok &= verify(calibrated_top_left.camera_x == 10000u && calibrated_top_left.camera_y == 48000u &&
                 calibrated_bottom_right.camera_x == 54800u && calibrated_bottom_right.camera_y == 13100u,
                 "asymmetric calibration anchors apply to both camera axes");
    const auto calibrated_outside = calibrated(-4.0, 224.0);
    ok &= verify(!calibrated_outside.on_screen && calibrated_outside.camera_x == 0xffffu &&
                 calibrated_outside.camera_y == 0xffffu, "calibration preserves the reload signal");
    for (double dpi : {1.0, 1.25, 1.5, 2.0}) {
        for (auto size : {vpn3::Point{1578, 932}, vpn3::Point{1024, 768}, vpn3::Point{900, 1100}}) {
            const auto view = vpn3::fit_arcade_image(size.x, size.y);
            const auto project = [&](double u, double v) {
                return vpn3::sample_aim({(view.x + u * view.width) / dpi,
                                         (view.y + v * view.height) / dpi}, {dpi, dpi}, view);
            };
            const auto middle = project(0.5, 0.5);
            ok &= verify(middle.on_screen && middle.camera_x == 0x7ffe &&
                         middle.camera_y == 0x7ffe, "center excludes the reserved 0x7fff");
            auto corners = 0;
            for (double u : {0.05, 0.95}) {
                for (double v : {0.05, 0.95}) {
                    const auto p = project(u, v);
                    ok &= verify(p.on_screen &&
                                 std::abs(p.cursor.x - (view.x + p.normalized.x * view.width)) < 1e-8 &&
                                 std::abs(p.cursor.y - (view.y + p.normalized.y * view.height)) < 1e-8,
                                 "rendered cursor and normalized aim must share the same pixel");
                    ok &= verify((p.camera_x < middle.camera_x) == (u < 0.5) &&
                                 (p.camera_y > middle.camera_y) == (v < 0.5),
                                 "camera X moves right and camera Y increases upward");
                    ++corners;
                }
            }
            const auto outside = project(-0.02, 0.5);
            const auto edge = project(0.995, 0.5);
            ok &= verify(corners == 4 && !outside.on_screen && outside.camera_x == 0xffff &&
                         outside.camera_y == 0xffff && !edge.on_screen,
                         "black bars and reload inset report lost aim");
        }
    }
    if (ok)
        std::cout << "Aim: passed center, corners, orientation and reload checks in "
                     "12 combinations of aspect ratio and DPI scale.\n";
    return ok ? 0 : 1;
}
