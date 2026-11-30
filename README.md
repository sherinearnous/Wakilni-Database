# Wakilni logistics demo

[Open the public demo](https://wakilni-class-demo.onrender.com/). Browsing orders and bookings is public. Creating orders and assigning shipments use the existing operator login on Render.

## Booking slots

In **Orders → New order**, enter an optional **Booking slot** in Beirut local time. Orders and shipment manifests show the preferred arrival time. The Orders list can filter by booking presence and date range. Shipment planning checks the receiving stop against the slot and suggests a dispatch time for new routes. Actual deliveries can still be recorded when they arrive early or late.

SQLite stores the slot on `"Order".bookingSlot` as nullable `TEXT` in `YYYY-MM-DDTHH:MM` format. The database checks that the value is a valid local datetime at or after order creation. The existing requested delivery field is still available.

- Apply `sql/booking_slot_migration.sql` once to an existing version 2 SQLite database. It preserves its existing records and leaves their slots empty.
- Use `sql/booking_slot_seed.sql` only on the synthetic starter data to populate example bookings.
- Both SQLite files included with the website already contain the upgrade and sample bookings.
