#pragma once

#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>

namespace vpn3 {
struct Point {
    double x, y;
};

struct Viewport {
    double x, y, width, height;
};

struct Aim {
    Point cursor;                 // The point to draw, in framebuffer pixels.
    Point normalized;             // Top-left origin, relative to the drawn game image.
    std::uint16_t camera_x, camera_y; // JVS camera sample, with Y increasing upward.
    bool on_screen;
};

using GunCalibration = std::array<Point, 9>;

inline std::uint16_t camera_code(double value) {
    const auto code = static_cast<std::uint16_t>(std::clamp(value, 1.0, 65534.0));
    return code == 0x7fff ? 0x7ffe : code;
}

inline Aim apply_calibration(Aim aim, const GunCalibration &points) {
    if (!aim.on_screen) {
        return aim;
    }

    // The guest calibration uses points at screen center and ±230 by ±140.
    // Its position is the inverse bilinear map of each of these four cells.
    constexpr std::size_t grid[3][3] = {{1, 5, 2}, {8, 0, 6}, {4, 7, 3}};
    const double screen_x = (aim.normalized.x - 0.5) * 640.0;
    const double screen_y = (aim.normalized.y - 0.5) * 448.0;
    const std::size_t column = screen_x < 0.0 ? 0u : 1u;
    const std::size_t row = screen_y < 0.0 ? 0u : 1u;
    const double x = screen_x / 230.0 + (column == 0u ? 1.0 : 0.0);
    const double y = screen_y / 140.0 + (row == 0u ? 1.0 : 0.0);
    const Point top_left = points[grid[row][column]];
    const Point top_right = points[grid[row][column + 1]];
    const Point bottom_left = points[grid[row + 1][column]];
    const Point bottom_right = points[grid[row + 1][column + 1]];
    aim.camera_x = camera_code(std::lerp(std::lerp(top_left.x, top_right.x, x),
                                         std::lerp(bottom_left.x, bottom_right.x, x), y));
    aim.camera_y = camera_code(std::lerp(std::lerp(top_left.y, top_right.y, x),
                                         std::lerp(bottom_left.y, bottom_right.y, x), y));
    return aim;
}

inline Viewport fit_arcade_image(double width, double height) {
    constexpr double aspect = 4.0 / 3.0;
    const double image_width = std::min(width, height * aspect);
    const double image_height = image_width / aspect;
    return {(width - image_width) / 2.0, (height - image_height) / 2.0,
            image_width, image_height};
}

inline Aim sample_aim(Point logical_mouse, Point framebuffer_per_logical_pixel,
                      Viewport view, double reload_inset = 0.01) {
    const Point cursor{logical_mouse.x * framebuffer_per_logical_pixel.x,
                       logical_mouse.y * framebuffer_per_logical_pixel.y};
    constexpr std::uint16_t lost = 0xffff;
    if (view.width <= 0.0 || view.height <= 0.0 ||
        !std::isfinite(cursor.x) || !std::isfinite(cursor.y)) {
        return {cursor, {}, lost, lost, false};
    }

    const Point aim{(cursor.x - view.x) / view.width, (cursor.y - view.y) / view.height};
    if (aim.x < reload_inset || aim.x > 1.0 - reload_inset ||
        aim.y < reload_inset || aim.y > 1.0 - reload_inset) {
        return {cursor, aim, lost, lost, false};
    }

    // Match the camera-space convention used by the PCSX2x6 Vampire Night driver.
    constexpr double visible_x = 230.0 / 320.0;
    constexpr double visible_y = 140.0 / 224.0;
    return {cursor, aim, camera_code((0.5 + (aim.x - 0.5) * visible_x) * 65535.0),
            camera_code((0.5 + (0.5 - aim.y) * visible_y) * 65535.0), true};
}
}
