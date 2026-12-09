//! Where the picture sits in the terminal.
//!
//! The map is usually bigger than the screen, and the reader's attention is one cell: the camera
//! answers one question — which part of the picture is on screen — so a key that moves the cursor
//! re-centres, and a press that moved the camera leaves it where the reader put it.

/// Which part of the picture the screen shows: the top-left corner of the visible area.
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq)]
pub struct Camera {
    pub x: i32,
    pub y: i32,
}

impl Camera {
    /// The camera that puts a point of the picture in the middle of the screen.
    ///
    /// A picture smaller than the screen is centred, air on both sides: a map that sat against the
    /// left edge would move every time it grew a cell. A bigger one is clamped to its own bounds,
    /// so a cell near an edge does not scroll the map off into blank space: the reader wants to
    /// see the map, not the air beside it.
    #[must_use]
    pub fn centred_on(
        middle_x: i32,
        middle_y: i32,
        screen: (i32, i32),
        picture: (i32, i32),
    ) -> Self {
        Self::aimed(middle_x, middle_y, screen, picture, 0)
    }

    /// The same, with `room` columns of allowance past the picture's right edge.
    ///
    /// A caret at the very edge of a wide cell is a caret at the very edge of the window, with
    /// nothing after it: the window may run past the map by this much, so the line being typed
    /// into comes to rest in the middle of the screen instead of against the frame.
    #[must_use]
    pub fn aimed(
        middle_x: i32,
        middle_y: i32,
        screen: (i32, i32),
        picture: (i32, i32),
        room: i32,
    ) -> Self {
        let (width, height) = screen;
        let (picture_width, picture_height) = picture;
        let x = if picture_width <= width {
            -((width - picture_width) / 2)
        } else {
            (middle_x - width / 2).clamp(0, picture_width - width + room)
        };
        let y = if picture_height <= height {
            -((height - picture_height) / 2)
        } else {
            (middle_y - height / 2).clamp(0, picture_height - height)
        };
        Self { x, y }
    }

    /// The camera moved by a press that dragged the picture.
    #[must_use]
    pub fn moved(self, dx: i32, dy: i32, screen: (i32, i32), picture: (i32, i32)) -> Self {
        let (width, height) = screen;
        let (picture_width, picture_height) = picture;
        Self {
            x: (self.x + dx).clamp(0, (picture_width - width).max(0)),
            y: (self.y + dy).clamp(0, (picture_height - height).max(0)),
        }
    }

    /// The picture cell at a screen position.
    #[must_use]
    pub fn at(&self, column: i32, row: i32) -> (i32, i32) {
        (self.x + column, self.y + row)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_cell_in_the_middle_of_a_big_map_is_in_the_middle_of_the_screen() {
        let camera = Camera::centred_on(100, 60, (80, 24), (400, 300));
        assert_eq!(camera, Camera { x: 60, y: 48 });
    }

    #[test]
    fn a_cell_near_an_edge_does_not_scroll_into_blank_space() {
        let camera = Camera::centred_on(2, 2, (80, 24), (400, 300));
        assert_eq!(camera, Camera { x: 0, y: 0 });
        let camera = Camera::centred_on(399, 299, (80, 24), (400, 300));
        assert_eq!(camera, Camera { x: 320, y: 276 });
    }

    #[test]
    fn a_map_smaller_than_the_screen_is_centred() {
        // air on both sides, so a map that grows a cell does not jump across the screen
        let camera = Camera::centred_on(10, 10, (80, 24), (40, 12));
        assert_eq!(camera, Camera { x: -20, y: -6 });
        let camera = Camera::centred_on(10, 10, (80, 24), (81, 12));
        assert_eq!(
            camera,
            Camera { x: 0, y: -6 },
            "one column too wide is not centred"
        );
    }

    #[test]
    fn a_caret_may_rest_with_room_after_it() {
        // a caret at the far right of a wide map: without room the window stops at the frame
        let camera = Camera::centred_on(199, 10, (80, 24), (200, 40));
        assert_eq!(camera.x, 120);
        let camera = Camera::aimed(199, 10, (80, 24), (200, 40), 26);
        assert_eq!(camera.x, 146, "the window may run past the map by a third");
    }

    #[test]
    fn a_drag_cannot_push_the_picture_off_the_screen() {
        let camera = Camera { x: 10, y: 10 }.moved(-40, -40, (80, 24), (400, 300));
        assert_eq!(camera, Camera { x: 0, y: 0 });
        let camera = Camera { x: 300, y: 200 }.moved(400, 400, (80, 24), (400, 300));
        assert_eq!(camera, Camera { x: 320, y: 276 });
    }

    #[test]
    fn a_screen_position_names_a_picture_cell() {
        let camera = Camera { x: 7, y: 3 };
        assert_eq!(camera.at(0, 0), (7, 3));
        assert_eq!(camera.at(12, 5), (19, 8));
    }
}
