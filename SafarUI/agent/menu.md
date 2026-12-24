# Safar Agent — Destination & Option Menu (`menu.md`)

Always use these exact IDs when calling Safar UI tools. All prices below are **sample planning estimates** in INR (verify live inventory before real bookings).

## Destinations (`destinationId`)

| ID | Name | Region | Typical Weekend Est. | Default Days | Distance from Delhi |
| --- | --- | --- | --- | --- | --- |
| `rishikesh` | Rishikesh | Uttarakhand | ₹4,900/person | 3 | 242 km |
| `landour` | Landour | Uttarakhand | ₹5,400/person | 2 | 288 km |
| `jaipur` | Jaipur | Rajasthan | ₹4,800/person | 2 | 280 km |
| `kasol` | Kasol | Himachal Pradesh | ₹5,800/person | 3 | 518 km |
| `gokarna` | Gokarna | Karnataka | ₹9,400/person | 3 | 1,920 km |
| `udaipur` | Udaipur | Rajasthan | ₹7,400/person | 2 | 662 km |

## Transport Modes (`transportMode` / `selectedMode`)

- `bus` — Overnight AC Volvo / Sleeper (Rishikesh ₹1,280 round-trip est., saves 1 stay night on 3-day trip)
- `train` — Express / Shatabdi rail (Rishikesh ₹1,460 round-trip est.)
- `cab` — Private SUV split across group (Rishikesh ₹2,450/person round-trip est. for 4)
- `flight` — Flight + transfer (Rishikesh ₹6,200 round-trip sample est., typically exceeds ₹5,000 budget)

*(Availability by destination: `rishikesh`: bus, train, cab, flight | `landour`: bus, train | `jaipur`: bus, train | `kasol`: bus | `gokarna`: train, flight | `udaipur`: train)*

## Stay Styles (`stayStyle` / `selectedStyle`)

- `hostel` — Budget bunk/group room (Rishikesh: Tapovan Courtyard Hostel, ₹620/night est.)
- `guesthouse` — Balanced courtyard/homestay (Rishikesh: Deodar Limewash Homestay, ₹1,150/night est.)
- `camp` — Riverside alpine tents (Rishikesh: Shivpuri River Meadow Camp, ₹1,550/night sample est.)

## Key Experience IDs (`targetId` / `experienceId`)

### Rishikesh
- `exp-kunjapuri` — Kunjapuri Sunrise Ridge Trek (`trek`, ₹520 est., 4h)
- `exp-rafting` — Shivpuri 16 km River Rafting (`adventure`, ₹950 est., 3h)
- `exp-neergarh` — Neer Garh Waterfall Trail (`trek`, ₹100 est., 2h)
- `exp-food-walk` — Tapovan & Ram Jhula Food Walk (`food`, ₹420 est., 2h 30m)
- `exp-beatles` — Chaurasi Kutia / Beatles Ashram (`culture`, ₹150 est., 1h 45m)
- `exp-aarti` — Triveni Ghat Evening Aarti (`calm`, Free, 1h)
- `exp-bungee` — Mohan Chatti Giant Swing (`adventure`, ₹1,200 est., 3h)
- `exp-cafe-dawn` — Little Buddha Riverside Chai (`food`, ₹260 est., 1h 15m)

### Other Destinations
- Landour: `lan-chakkar` (Free), `lan-bakehouse` (₹480 est.)
- Jaipur: `jpr-stepwell` (Free), `jpr-nahargarh` (₹120 est.), `jpr-food` (₹310 est.)
- Kasol: `ksl-chalal` (Free)
- Gokarna: `gok-trail` (Free)
- Udaipur: `udp-ambrai` (Free), `udp-bahn` (₹200 est.)

## Workspace Views (`view`)
- `explore` — Cover, crew board, transit ticket, recommendations
- `map` — Full-width spatial map exploration
- `itinerary` — Day-by-day route timeline, notched ticket, expenditure ledger
- `journal` — Completed travel document & packing checklist
