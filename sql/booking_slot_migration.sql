PRAGMA foreign_keys = ON;
BEGIN IMMEDIATE;

-- Optional preferred arrival in Beirut local time, with minute precision.
ALTER TABLE "Order" ADD COLUMN bookingSlot TEXT DEFAULT NULL
    CHECK (bookingSlot IS NULL OR (
        length(bookingSlot) = 16
        AND substr(bookingSlot, 12, 2) BETWEEN '00' AND '23'
        AND strftime('%Y-%m-%dT%H:%M', bookingSlot, '+0 minutes') IS bookingSlot
        AND bookingSlot >= substr(orderDateAndTime, 7, 4) || '-' ||
            substr(orderDateAndTime, 4, 2) || '-' || substr(orderDateAndTime, 1, 2) ||
            'T' || substr(orderDateAndTime, 12)
    ));

CREATE INDEX idx_order_booking_slot ON "Order" (bookingSlot) WHERE bookingSlot IS NOT NULL;

PRAGMA user_version = 3;
COMMIT;
