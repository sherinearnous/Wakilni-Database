PRAGMA foreign_keys = ON;
BEGIN IMMEDIATE;

-- Synthetic seed only. Use the planned receiving stop for some allocated orders,
-- and the existing requested appointment for some unallocated pending orders.
WITH candidates AS (
    SELECT o.orderID, o.orderDateAndTime,
           coalesce(
               (SELECT min(strftime('%Y-%m-%dT%H:%M',
                   substr(ss.plannedStopArrival, 7, 4) || '-' ||
                   substr(ss.plannedStopArrival, 4, 2) || '-' ||
                   substr(ss.plannedStopArrival, 1, 2) || substr(ss.plannedStopArrival, 11)))
                FROM ShipmentOrder so
                JOIN "Shipment Stop" ss USING (shipmentID)
                WHERE so.orderID = o.orderID AND ss.businesslocationID = o.businesslocationID
                  AND ss.shipmentstopActionType = 'Delivery' AND ss.shipmentstopStatus <> 'Cancelled'),
               CASE WHEN o.status = 'Pending'
                         AND NOT EXISTS (SELECT 1 FROM ShipmentOrder so WHERE so.orderID = o.orderID)
                         AND substr(o.requestedDeliveryDateAndTime, 12) BETWEEN '08:00' AND '18:00'
                   THEN substr(o.requestedDeliveryDateAndTime, 7, 4) || '-' ||
                        substr(o.requestedDeliveryDateAndTime, 4, 2) || '-' ||
                        substr(o.requestedDeliveryDateAndTime, 1, 2) || 'T' ||
                        substr(o.requestedDeliveryDateAndTime, 12)
               END
           ) AS bookingSlot
    FROM "Order" o
    WHERE o.orderType IN ('Delivery', 'Exchange')
      AND o.status NOT IN ('Cancelled', 'Returned')
      AND o.orderID BETWEEN 'OR000001' AND 'OR001862'
      AND CAST(substr(o.orderID, 3) AS INTEGER) % 4 = 1
)
UPDATE "Order" AS o
SET bookingSlot = c.bookingSlot
FROM candidates c
WHERE o.orderID = c.orderID AND o.bookingSlot IS NULL
  AND c.bookingSlot >= substr(c.orderDateAndTime, 7, 4) || '-' ||
      substr(c.orderDateAndTime, 4, 2) || '-' || substr(c.orderDateAndTime, 1, 2) ||
      'T' || substr(c.orderDateAndTime, 12)
  AND (o.status <> 'Pending' OR c.bookingSlot >= '2026-11-22T16:06');

COMMIT;
