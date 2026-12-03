"""python seed.py — adds demo parking listings around each stadium's next few events, owned by one demo host
(demohost / password1). Load the home page once first, so the Ticketmaster sync has filled in the events.
Safe to run again: events that already have demo listings are skipped."""
import math, random
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import bcrypt
from app.models import init_db, SessionLocal, User, Listing, Event
from app.services import haversine_m
from app.venues import VENUES

EVENTS_PER_VENUE = 3     # how many upcoming events per stadium get demo spots
SPOTS_PER_EVENT = 4      # how many demo spots each of those events gets
SECURITY = ["Gated driveway", "Camera on garage", "Well-lit street", "Host home during the event", ""]

# Returns the point that's a given number of meters from (lat, lng), in a given compass direction.
def offset(lat, lng, meters, bearing_deg):
    b = math.radians(bearing_deg)
    dlat = meters * math.cos(b) / 110540
    dlng = meters * math.sin(b) / (111320 * math.cos(math.radians(lat)))
    return lat + dlat, lng + dlng

random.seed(42)   # same "random" spots every time, so results are repeatable
init_db()
with SessionLocal() as s:
    # Reuse the demo host if it already exists, otherwise create it.
    host = s.query(User).filter(User.username == "demohost").first()
    if not host:
        pw = bcrypt.hashpw(b"password1", bcrypt.gensalt()).decode()
        host = User(name="Demo Host", username="demohost", email="demohost@example.com", phone="555-0100",
                    pw_hash=pw, role="host", address="Demo address")
        s.add(host)
        s.flush()   # gives the host an id before the listings use it

    today = datetime.now().strftime("%Y-%m-%d")
    added = 0
    for venue in VENUES:
        events = (s.query(Event)
                  .filter(Event.venue_id == venue["tm_id"], Event.date >= today)
                  .order_by(Event.date, Event.time).limit(EVENTS_PER_VENUE).all())
        if not events:
            print(f"No upcoming events for {venue['name']}. Load the home page first so the sync runs.")
            continue

        for e in events:
            # Skip events that already have demo spots, so running this again doesn't add duplicates.
            if s.query(Listing).filter(Listing.event_id == e.id, Listing.host_id == host.id).first():
                continue

            # Each spot opens 3 hours before the event and closes 4 hours after it starts, in the venue's time zone.
            starts = datetime.fromisoformat(f"{e.date} {e.time}").replace(tzinfo=ZoneInfo(e.timezone))
            for n in range(SPOTS_PER_EVENT):
                # A random point 300 to 1,500 meters from the stadium, in a random direction.
                lat, lng = offset(e.lat, e.lng, random.randint(300, 1500), random.randint(0, 359))
                dist = round(haversine_m(e.lat, e.lng, lat, lng))
                s.add(Listing(host_id=host.id, event_id=e.id, address=f"Demo spot {n + 1} near {venue['name']}",
                              price=random.choice([15, 20, 25, 30, 40]),
                              start_at=starts - timedelta(hours=3), end_at=starts + timedelta(hours=4),
                              overstay=random.choice([0, 5, 10]), security=random.choice(SECURITY),
                              stacked=random.random() < 0.3,
                              lat=lat, lng=lng, dist=dist, walk=max(1, round(dist / 80))))
                added += 1

    s.commit()
    print(f"Added {added} demo listings.")
