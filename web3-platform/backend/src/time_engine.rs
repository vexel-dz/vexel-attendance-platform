//! Workforce time engine: overnight shifts, grace periods, break deduction and
//! tiered overtime (regular / night differential / weekend-holiday).
//!
//! All values are minutes since midnight; a shift where `end < start` crosses
//! midnight (the end is shifted by 1440).

/// Normalized shift window: (start, end) with end possibly > 1440.
pub fn shift_window(start_min: i64, end_min: i64) -> (i64, i64) {
    if end_min <= start_min {
        (start_min, end_min + 1440)
    } else {
        (start_min, end_min)
    }
}

/// Worked minutes between two punches, overnight-aware, minus breaks.
/// Capped at 16h so clock skew or garbage punches can never inflate a day.
pub fn worked_minutes(check_in: i64, check_out: i64, break_minutes: i64) -> i64 {
    let out = if check_out < check_in { check_out + 1440 } else { check_out };
    ((out - check_in).max(0) - break_minutes.max(0))
        .max(0)
        .min(16 * 60)
}

/// Late minutes after applying the grace period.
pub fn late_minutes(check_in: i64, shift_start: i64, grace: i64) -> i64 {
    let in_shift = if check_in < shift_start - 720 { check_in + 1440 } else { check_in };
    (in_shift - shift_start - grace).max(0)
}

/// Early-out minutes after applying the grace period.
pub fn early_out_minutes(check_out: i64, shift_end: i64, grace: i64) -> i64 {
    let out = if check_out < shift_end - 720 { check_out + 1440 } else { check_out };
    (shift_end - out - grace).max(0)
}

/// Overtime breakdown in minutes: (regular, night, weekend_holiday).
/// Tiers: weekend/holiday work wins over night; night covers 21:00-06:00.
pub fn overtime_breakdown(
    check_out: i64,
    shift_end: i64,
    grace: i64,
    is_weekend_or_holiday: bool,
    is_night_shift: bool,
) -> (i64, i64, i64) {
    let out = if check_out < shift_end - 720 { check_out + 1440 } else { check_out };
    let extra = (out - shift_end - grace).max(0);
    if extra == 0 {
        return (0, 0, 0);
    }
    if is_weekend_or_holiday {
        (0, 0, extra)
    } else if is_night_shift {
        (0, extra, 0)
    } else {
        (extra, 0, 0)
    }
}

/// Unpaid break minutes beyond the paid allowance.
pub fn excess_break_minutes(break_minutes: i64, paid_allowance: i64) -> i64 {
    (break_minutes - paid_allowance).max(0)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn overnight_shift_window() {
        assert_eq!(shift_window(22 * 60, 6 * 60), (1320, 1800));
        assert_eq!(shift_window(8 * 60, 16 * 60), (480, 960));
    }

    #[test]
    fn overnight_worked_minutes() {
        // 22:00 -> 06:00 with a 30 min break = 7h30.
        assert_eq!(worked_minutes(1320, 360, 30), 450);
        // Normal day 08:00 -> 16:00 with 60 min break = 7h.
        assert_eq!(worked_minutes(480, 960, 60), 420);
        // out < in is treated as an overnight session (capped at 16h).
        assert_eq!(worked_minutes(960, 480, 0), 960);
        // Absurd spans are capped, never inflated.
        assert_eq!(worked_minutes(100, 90, 0), 960);
        // A break longer than the session never yields negative hours.
        assert_eq!(worked_minutes(480, 520, 120), 0);
    }

    #[test]
    fn grace_period() {
        assert_eq!(late_minutes(8 * 60 + 5, 8 * 60, 10), 0); // inside grace
        assert_eq!(late_minutes(8 * 60 + 25, 8 * 60, 10), 15); // 25 - 10 grace
        assert_eq!(early_out_minutes(16 * 60 - 20, 16 * 60, 10), 10);
    }

    #[test]
    fn overtime_tiers() {
        // 30 min after shift end, 10 grace -> 20 regular.
        assert_eq!(overtime_breakdown(16 * 60 + 30, 16 * 60, 10, false, false), (20, 0, 0));
        // Night shift gets the night differential.
        assert_eq!(overtime_breakdown(6 * 60 + 30, 6 * 60, 10, false, true), (0, 20, 0));
        // Weekend wins over night.
        assert_eq!(overtime_breakdown(6 * 60 + 30, 6 * 60, 10, true, true), (0, 0, 20));
        // No overtime inside grace.
        assert_eq!(overtime_breakdown(16 * 60 + 5, 16 * 60, 10, false, false), (0, 0, 0));
    }

    #[test]
    fn break_allowance() {
        assert_eq!(excess_break_minutes(45, 30), 15);
        assert_eq!(excess_break_minutes(20, 30), 0);
    }
}
