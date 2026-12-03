# This Code Was Ai Generated
 # Standard Utilities: Sets up environment variables (os), text pattern matching (re), date formatting (datetime), file path management (Path), and advanced type hints (typing).
 # Security & Authentication: Imports bcrypt for password hashing and jwt for generating secure JSON Web Tokens.
 # FastAPI Ecosystem: Pulls in components to create the web app, manage cross-origin restrictions (CORS), and protect routes.
 # Data Validation & ORM: Imports pydantic to enforce data types and sqlalchemy to manage database sessions.
import os, re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Annotated, Literal

import bcrypt, jwt
from fastapi import Depends, FastAPI, File, HTTPException, Response, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from .models import SessionLocal, User, Event, Listing, Booking, init_db
from fastapi.staticfiles import StaticFiles
from zoneinfo import ZoneInfo
from .ticketmaster import maybe_sync
from .venues import VENUES
from .services import haversine_m

CHICAGO = ZoneInfo("America/Chicago")

# Combines an event's date ("2026-11-15") with a time ("09:00") into a full Chicago date-time.
def at(date_str: str, hhmm: str, tz: ZoneInfo = CHICAGO) -> datetime:
    return datetime.fromisoformat(f"{date_str} {hhmm}").replace(tzinfo=tz)
# Environment Constants: Sets a secret key for security signatures.
# CORS Settings: Enables broad Cross-Origin Resource Sharing (*) so external frontend clients can communicate with the backend.
# Auth Protocol: Instantiates HTTPBearer to intercept incoming Authorization: Bearer <token> request headers.

SECRET = os.environ.get("JWT_SECRET", "dev-only-change-me")
STATIC = Path(__file__).resolve().parent.parent / "static"
HIDDEN_STATUSES = ["canceled", "cancelled", "postponed"]   # events with these statuses don't show on the site

app = FastAPI(title="gamedayParking")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])  # tighten in prod
app.mount("/static", StaticFiles(directory=STATIC), name="static")
bearer = HTTPBearer(auto_error=False)
# App Startup: Triggers init_db() to automatically spin up or verify your database tables when the web server first boots.
# Session Lifecycle: get_db() yields a temporary database connection block. Using Python's context manager (with), it guarantees 
# the session automatically closes after a request finishes.

@app.on_event("startup")
def _startup(): 
    init_db()

def get_db():
    with SessionLocal() as s:
        yield s


DB = Annotated[Session, Depends(get_db)]
# make_token: Packages a user's unique ID (uid) into a secure JSON Web Token that expires exactly 7 days after issue.
# ---------- auth ----------
def make_token(uid: str) -> str:
    return jwt.encode({"sub": uid, "exp": datetime.now(timezone.utc) + timedelta(days=7)}, SECRET, "HS256")

# current_user: Intercepts incoming bearer credentials, decodes the JWT using the SECRET key, and grabs the user's ID. If the token is fake, expired,
# or doesn't map to a real database user, it immediately stops execution and drops a 401 Unauthorized error.
def current_user(db: DB, cred: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]) -> User:
    try:
        uid = jwt.decode(cred.credentials, SECRET, ["HS256"])["sub"]
    except Exception:
        raise HTTPException(401, "Sign in required.")
    u = db.get(User, uid)
    if not u: raise HTTPException(401, "Sign in required.")
    return u
# Me Shortcut: Serves as a reusable dependency injection tag. Any API route featuring u: Me will automatically enforce authentication before running.
Me = Annotated[User, Depends(current_user)]

#  SignupIn: Validates the payload when a new user registers. It requires name, username, phone, and a password at least 8 characters long, plus a valid formatted email via Pydantic's EmailStr.
class SignupIn(BaseModel):
    name: str = Field(min_length=1); 
    username: str = Field(min_length=1)
    email: EmailStr; 
    phone: str = Field(min_length=1); 
    password: str = Field(min_length=8)

# LoginIn: Simple schema expecting a username and password for logging in.
class LoginIn(BaseModel):
    username: str; 
    password: str

# UserOut: Defines what user data is returned to the client (hiding sensitive fields like password hashes).
class UserOut(BaseModel):
    id: str; 
    name: str; 
    username: str; 
    email: str; 
    phone: str; 
    role: str; 
    address: str | None
    # allows it to read data straight from a SQLAlchemy database model instance:
    model_config = {"from_attributes": True}

# TokenOut: Wraps an authentication token string and the associated UserOut object together in the response.
class TokenOut(BaseModel):
    token: str; 
    user: UserOut



# Queries the database to make sure neither the username nor the email already exists. If found, it raises a 409 Conflict HTTP error.
# Strips whitespace and lowercases the username and email so logins are case-insensitive and clean.
@app.post("/auth/signup", response_model=TokenOut, status_code=201)
def signup(d: SignupIn, db: DB):
    if db.query(User).filter(User.username == d.username.strip().lower()).first():
        raise HTTPException(409, "That username is taken. Choose another.")
    if db.query(User).filter(User.email == d.email.lower()).first():
        raise HTTPException(409, "An account with that email already exists.")
    #Uses bcrypt with a generated salt to safely hash the plaintext password before saving it.
    u = User(name=d.name.strip(), username=d.username.strip().lower(), email=d.email.lower(),
             phone=d.phone.strip(), pw_hash=bcrypt.hashpw(d.password.encode(), bcrypt.gensalt()).decode())
    # Adds the new User object to the session and commits it
    db.add(u); 
    db.commit()
    return TokenOut(token=make_token(u.id), user=u)

# What it does: Authenticates existing users at POST /auth/login.
# Key details:
	# Looks up the user by their lowercase/trimmed username.
	# Verifies the submitted password against the stored bcrypt hash using bcrypt.checkpw().
	# If the user doesn't exist or the password fails, it raises an HTTP 401 Unauthorized error.
	# If valid, it generates and returns a new auth token and the user's data.
@app.post("/auth/login", response_model=TokenOut)
def login(d: LoginIn, db: DB):
    # Finds the user in the database by matching the lowercased, stripped username.
    u = db.query(User).filter(User.username == d.username.strip().lower()).first()
    # Checks if the user exists and verifies the incoming password against the stored bcrypt hash.
    if not u or not bcrypt.checkpw(d.password.encode(), u.pw_hash.encode()):
        #If the username or password fails to match, it throws a 401 Unauthorized error with a generic message.
        raise HTTPException(401, "Username or password doesn't match. Check both and try again.")
    # Token Issuance: If valid, it returns a new auth token and user profile via TokenOut.
    return TokenOut(token=make_token(u.id), user=u)

#Fetches the currently authenticated user's profile at GET /me.
@app.get("/me", response_model=UserOut)
def me(u: Me): 
    return u


# ---------- events and parking spots (public: no login needed) ----------
# EventOut: What the API sends for one event. spots is how many parking spots hosts have listed for it.
class EventOut(BaseModel):
    id: str; name: str; venue: str; date: str; time: str; lat: float; lng: float; category: str = "other"
    spots: int = 0

# ListingOut: What the API sends for one parking spot. dist is in metres and walk in minutes, both measured from the venue.
class ListingOut(BaseModel):
    id: str; address: str; price: float; start_at: datetime; end_at: datetime; overstay: float
    security: str; stacked: bool; lat: float; lng: float; dist: int; walk: int; 
    photos: list[str] = []   # links to the host's spot photos, in display order
    model_config = {"from_attributes": True}

# EventSpots: One event together with its spots, so the browse page needs only ONE request.
class EventSpots(BaseModel):
    event: EventOut
    listings: list[ListingOut]

# GET /events: upcoming events, soonest first, each with its spot count.
# cutoff is yesterday (in UTC) so an event happening tonight isn't dropped early because of time zones;
# the home page hides anything already past in the visitor's own time zone.
# Cache-Control lets the browser reuse the answer for 30 seconds, which cuts repeat requests to the database.
@app.get("/events", response_model=list[EventOut])
def events(db: DB, response: Response):
    maybe_sync(db)   # refreshes from Ticketmaster if the last sync is over 12 hours old
    response.headers["Cache-Control"] = "public, max-age=30"
    cutoff = (datetime.now(timezone.utc) - timedelta(days=1)).strftime("%Y-%m-%d")
    counts = dict(db.query(Listing.event_id, func.count(Listing.id)).filter(Listing.active).group_by(Listing.event_id).all())
    venue_ids = [v["tm_id"] for v in VENUES]
    rows = (db.query(Event)
            .filter(Event.date >= cutoff,
                    Event.venue_id.in_(venue_ids),
                    Event.status.notin_(HIDDEN_STATUSES))
            .order_by(Event.date, Event.time).all())
    return [EventOut(id=e.id, name=e.name, venue=e.venue, date=e.date, time=e.time,
                     lat=e.lat, lng=e.lng, spots=counts.get(e.id, 0), category=e.category) for e in rows]
# GET /events/{event_id}/listings: the parking spots for one event, closest to the venue first.
# Distances and walking times were stored when each listing was created, so this is just a sorted read.
# Returns 404 if the event id doesn't exist. An event with no spots returns an empty list (the page shows the empty message).
@app.get("/events/{event_id}/listings", response_model=EventSpots)
def event_listings(event_id: str, db: DB, response: Response):
    e = db.get(Event, event_id)
    if not e:
        raise HTTPException(404, "Event not found.")
    response.headers["Cache-Control"] = "public, max-age=15"
    spots = db.query(Listing).filter(Listing.event_id == e.id, Listing.active).order_by(Listing.dist).all()
        # One query for every host's photo ids, then grouped by host, in display order.
    host_ids = {l.host_id for l in spots}
    photo_rows = (db.query(SpotPhoto.id, SpotPhoto.host_id)
                  .filter(SpotPhoto.host_id.in_(host_ids))
                  .order_by(SpotPhoto.position).all())
    photos_by_host = {}
    for photo_id, host_id in photo_rows:
        photos_by_host.setdefault(host_id, []).append(f"/photos/{photo_id}")
    return EventSpots(
        event=EventOut(id=e.id, name=e.name, venue=e.venue, date=e.date, time=e.time,
                       lat=e.lat, lng=e.lng, spots=len(spots)),
                listings=[ListingOut.model_validate(l).model_copy(update={"photos": photos_by_host.get(l.host_id, [])})
                  for l in spots])


# ---------- host upgrade ----------
from .services import geocode, GeocoderUnavailable

# AddressIn: the address fields the form sends. State must be 2 letters, ZIP must be 5 digits.
class AddressIn(BaseModel):
    street: str = Field(min_length=1)
    city: str = Field(min_length=1)
    state: str = Field(min_length=2, max_length=2)
    zip_code: str = Field(pattern=r"^\d{5}$")

# AddressCheckOut: whether the address was found, plus the cleaned-up address and coordinates if it was.
class AddressCheckOut(BaseModel):
    valid: bool
    matched_address: str | None = None
    lat: float | None = None
    lng: float | None = None

# Joins the form fields into the one-line format the Census Geocoder expects.
def one_line(d: AddressIn) -> str:
    return f"{d.street.strip()}, {d.city.strip()}, {d.state.strip().upper()} {d.zip_code.strip()}"

# Joins the form fields into one line and asks the Census Geocoder (in services.py) whether it's a real address.
@app.post("/host/validate-address", response_model=AddressCheckOut)
def validate_address(d: AddressIn):
    try:
        g = geocode(one_line(d))
    except GeocoderUnavailable:
        raise HTTPException(502, "Couldn't reach the address checker. Try again in a moment.")
    if not g:
        return AddressCheckOut(valid=False)
    return AddressCheckOut(valid=True, matched_address=g["address"], lat=g["lat"], lng=g["lng"])

# POST /host/upgrade: turns a logged-in guest into a host and saves their address and coordinates.
# The address is checked again here instead of trusting coordinates sent from the browser.
@app.post("/host/upgrade", response_model=UserOut)
def upgrade_to_host(d: AddressIn, u: Me, db: DB):
    if u.role != "guest":
        raise HTTPException(409, "This account is already a host.")
    try:
        g = geocode(one_line(d))
    except GeocoderUnavailable:
        raise HTTPException(502, "Couldn't reach the address checker. Try again in a moment.")
    if not g:
        raise HTTPException(422, "That address couldn't be found. Check it and try again.")
    u.address, u.lat, u.lng, u.role = g["address"], g["lat"], g["lng"], "host"
    db.commit()
    return u


# ---------- booking ----------
# The booking feature: a guest picks a parking spot, chooses their hours, enters a licence plate, pays by card (Stripe test mode)
# and gets a confirmation. POST /bookings does the work in the order of the task list: bchk (is it free?) -> bpay (charge) -> bsave (save).
import os
from fastapi import Request
from starlette.concurrency import run_in_threadpool
from .services import lock_for, is_available, charge, refund, refund_booking, PaymentDeclined, PaymentUnavailable   # >>> CANCEL FEATURE (changed: added refund_booking)
# Stripe's "webhook secret" proves a webhook message really came from Stripe. Set it as an environment variable.
WEBHOOK_SECRET = os.environ.get("STRIPE_WEBHOOK_SECRET", "")

# ListingDetail: one parking spot together with its event, so the booking page needs only ONE request.
class ListingDetail(BaseModel):
    event: EventOut
    listing: ListingOut

# GET /listings/{listing_id}: the details shown at the top of the booking page. Public, like the browse routes.
@app.get("/listings/{listing_id}", response_model=ListingDetail)
def listing_detail(listing_id: str, db: DB):
    l = db.get(Listing, listing_id)
    if not l:
        raise HTTPException(404, "That parking spot couldn't be found.")
    e = db.get(Event, l.event_id)
    return ListingDetail(
        event=EventOut(id=e.id, name=e.name, venue=e.venue, date=e.date, time=e.time, lat=e.lat, lng=e.lng),
        listing=ListingOut.model_validate(l))

# GET /booking/config: hands the browser Stripe's PUBLISHABLE key (starts with pk_test_). Unlike the secret key it is safe to expose.
@app.get("/booking/config")
def booking_config():
    return {"publishable_key": os.environ.get("STRIPE_PUBLISHABLE_KEY", "")}

# BookingIn: what the booking form sends. start and end must look like "HH:MM" (24-hour clock).
# payment_method_id comes from Stripe's card form. request_id is a random code the browser makes for each checkout attempt.
HHMM = r"^([01]\d|2[0-3]):[0-5]\d$"
class BookingIn(BaseModel):
    listing_id: str
    start: str = Field(pattern=HHMM)
    end: str = Field(pattern=HHMM)
    plate: str = Field(min_length=1, max_length=12)
    payment_method_id: str = Field(min_length=1)
    request_id: str = Field(min_length=8, max_length=64)

# BookingOut: the confirmed booking, with everything the confirmation screen shows. amount is in dollars here.
class BookingOut(BaseModel):
    id: str; event: str; venue: str; address: str; date: str
    start: str; end: str; plate: str; amount: float
 # >>> CANCEL FEATURE (new): two extra fields so the My bookings page knows what to show
    cancelled: bool = False     # True once the booking has been cancelled and refunded
    can_cancel: bool = False    # True while the guest is still allowed to cancel it (the page shows the Cancel button only then)
    # <<< END CANCEL FEATURE
    # >>> CANCEL FEATURE (new): the cancellation rule
# Cancellation rule: a guest can cancel up to the day before the event and gets a FULL refund.
# Change this number to change the rule (1 = until the day before, 2 = until two days before, and so on).
CANCEL_DAYS_BEFORE = 1

# True if a booking for this event is still allowed to be cancelled. There are two cases:
#   1. If Ticketmaster has marked the event canceled or postponed, the guest can ALWAYS cancel for a refund,
#      because it is not their fault the event isn't going ahead as planned.
#   2. Otherwise the guest can cancel until CANCEL_DAYS_BEFORE days before the event. Days are counted in the stadium's own
#      time zone (a game in Denver counts Denver's dates), so the rule works the same wherever the stadium is.
def cancel_allowed(e: Event) -> bool:
    if e.status in HIDDEN_STATUSES:
        return True
    try:
        today = datetime.now(ZoneInfo(e.timezone)).date()
    except Exception:
        today = datetime.now(CHICAGO).date()          # unknown time zone name, so fall back to Chicago
    event_day = datetime.strptime(e.date, "%Y-%m-%d").date()
    return event_day - today >= timedelta(days=CANCEL_DAYS_BEFORE)
# <<< END CANCEL FEATURE
# Builds a BookingOut by looking up the spot and event that a saved booking belongs to.
def booking_out(b: Booking, db: Session) -> BookingOut:
    l = db.get(Listing, b.listing_id)
    e = db.get(Event, l.event_id)
    canceled = b.status == "canceled"                  # >>> CANCEL FEATURE (new line): a canceled booking keeps its row, so there is always a record
    return BookingOut(id=b.id, event=e.name, venue=e.venue, address=l.address, date=e.date,
                      start=b.start_at.astimezone(CHICAGO).strftime("%H:%M"),
                      end=b.end_at.astimezone(CHICAGO).strftime("%H:%M"),
                      plate=b.plate, amount=b.amount / 100,
                      cancelled=canceled, can_cancel=(b.status == "confirmed") and cancel_allowed(e))   # >>> CANCEL FEATURE (changed: the two new fields are filled in here)
# POST /bookings: book and pay for a spot. The guest must be signed in (u: Me).
@app.post("/bookings", response_model=BookingOut, status_code=201)
def create_booking(d: BookingIn, u: Me, db: DB):
    l = db.get(Listing, d.listing_id)
    if not l:
        raise HTTPException(404, "That parking spot couldn't be found.")
    e = db.get(Event, l.event_id)

    # Basic checks before any money is involved. (All errors from here to the charge mean "you were NOT charged".)
    yesterday = (datetime.now(timezone.utc) - timedelta(days=1)).strftime("%Y-%m-%d")   # same cushion as GET /events
    if e.date < yesterday:
        raise HTTPException(422, "This event has already happened.")

    # The form sends "HH:MM" times. Combine them with the event's date to get full date-times.
    start_at = at(e.date, d.start)
    end_at = at(e.date, d.end)
    if end_at <= start_at:
        end_at += timedelta(days=1)   # the booking runs past midnight
    # The booking has to fit inside the host's available window.
    if start_at < l.start_at or end_at > l.end_at:
        opens = l.start_at.astimezone(CHICAGO).strftime("%H:%M")
        closes = l.end_at.astimezone(CHICAGO).strftime("%H:%M")
        raise HTTPException(422, f"Choose a time between {opens} and {closes}.")

    plate = re.sub(r"[^A-Z0-9 -]", "", d.plate.upper()).strip()   # keep letters, numbers, spaces and dashes only
    if not plate:
        raise HTTPException(422, "Enter your licence plate.")

    # Take this spot's lock so two guests can't check out for the same spot at the same time (see services.py).
    with lock_for(l.id):
        # Double-click protection: if this exact checkout attempt was already completed, just return that booking.
        done = db.query(Booking).filter(Booking.request_id == d.request_id).first()
        if done:
            if done.guest_id != u.id:
                raise HTTPException(409, "That checkout belongs to another account.")
            return booking_out(done, db)

        # bchk: is the spot free for the whole window? We ask BEFORE charging anyone.
        if not is_available(db, l.id, start_at, end_at):
            raise HTTPException(409, "Sorry, that spot is already booked for part of that time. Pick another time or spot. You have not been charged.")

        # bpay: charge the card. If it fails we stop here and the database is never touched.
        amount = round(l.price * 100)    # dollars to cents
        notes = dict(listing_id=l.id, guest_id=u.id, start=d.start, end=d.end, plate=plate, request_id=d.request_id)
        try:
            payment_id = charge(amount, d.payment_method_id, d.request_id, notes)
        except PaymentDeclined as ex:
            raise HTTPException(402, str(ex))
        except PaymentUnavailable:
            raise HTTPException(503, "Our payment system is having trouble right now. You have not been charged. Please try again in a few minutes.")

        # bsave: the money is taken, so save the booking. Once saved, the spot counts as taken for those hours
        # because is_available() looks at this table.
        try:
            b = Booking(listing_id=l.id, guest_id=u.id, plate=plate, start_at=start_at, end_at=end_at,
                        amount=amount, payment_intent_id=payment_id, request_id=d.request_id)
            db.add(b)
            db.commit()
        except Exception as ex:
            # Paid but not saved would be the worst outcome, so undo the payment and say so.
            print("Booking save failed:", repr(ex))
            db.rollback()
            refund(payment_id)
            raise HTTPException(500, "We couldn't save your booking, so your payment is being refunded. Please try again.")
    return booking_out(b, db)

# GET /bookings/{booking_id}: shows one booking on the confirmation screen. Only the guest who made it can see it.
@app.get("/bookings/{booking_id}", response_model=BookingOut)
def get_booking(booking_id: str, u: Me, db: DB):
    b = db.get(Booking, booking_id)
    if not b or b.guest_id != u.id:
        raise HTTPException(404, "Booking not found.")
    return booking_out(b, db)
# >>> CANCEL FEATURE (new section): the two routes that list bookings and cancel one
# ---------- cancelling a booking ----------
# GET /bookings: every booking the signed-in guest has made, newest first. The "My bookings" page uses this.
@app.get("/bookings", response_model=list[BookingOut])
def my_bookings(u: Me, db: DB):
    rows = db.query(Booking).filter(Booking.guest_id == u.id).order_by(Booking.created_at.desc()).all()
    return [booking_out(b, db) for b in rows]

# POST /bookings/{booking_id}/cancel: cancels one booking and refunds the guest in full.
# Steps: (1) make sure it is theirs, (2) make sure the cancellation rule still allows it, (3) refund the money with Stripe,
# (4) ONLY THEN mark the booking "canceled", which frees the spot for other guests (is_available ignores canceled bookings).
# The money goes back first on purpose: if the refund fails, the booking stays active and the guest hasn't lost anything.
@app.post("/bookings/{booking_id}/cancel", response_model=BookingOut)
def cancel_booking(booking_id: str, u: Me, db: DB):
    b = db.get(Booking, booking_id)
    if not b or b.guest_id != u.id:                  # someone else's booking looks the same as one that doesn't exist
        raise HTTPException(404, "Booking not found.")
    l = db.get(Listing, b.listing_id)
    e = db.get(Event, l.event_id)

    # Use the same per-spot lock as booking, so a cancel and a new booking for this spot can't collide.
    with lock_for(l.id):
        db.refresh(b)                                # re-read the booking in case it changed a moment ago
        if b.status == "canceled":                   # already canceled (maybe the button was pressed twice): nothing more to do
            return booking_out(b, db)
        if b.status != "confirmed":
            raise HTTPException(409, "This booking can't be cancelled.")
        if not cancel_allowed(e):
            raise HTTPException(409, "This booking can no longer be cancelled because the event is too close.")

        try:
            refund_booking(b.payment_intent_id, b.id)
        except PaymentUnavailable:
            raise HTTPException(503, "We couldn't process the refund right now, so your booking has NOT been cancelled and you have not lost anything. Please try again in a few minutes.")

        try:
            b.status = "canceled"
            db.commit()
        except Exception as ex:
            # Refunded but not marked canceled. Pressing Cancel again is safe: the refund is not repeated, and this step is retried.
            print("Cancel save failed:", repr(ex))
            db.rollback()
            raise HTTPException(500, "Your refund went through, but we couldn't update your booking. Please press Cancel again to finish.")
    return booking_out(b, db)
# <<< END CANCEL FEATURE (new section)
# ---------- Stripe webhook (safety net) ----------
# A webhook is Stripe calling OUR server to say "this payment succeeded". We normally save the booking right away in
# POST /bookings, but a crash or a lost connection at the wrong moment could leave a paid guest with no booking.
# This catches that: when Stripe reports a successful payment we don't have a booking for, we create it (or refund it if
# the spot has since been taken). If Stripe can't reach us it retries for a few days, so a short outage is covered.
# To use it, add https://YOUR-SITE/stripe/webhook in the Stripe dashboard (event: payment_intent.succeeded)
# and copy its signing secret into STRIPE_WEBHOOK_SECRET.
def recover_booking(pi: dict) -> None:
    notes = pi.get("metadata") or {}
    if not notes.get("listing_id"):
        return                                           # not a payment made by our booking form
    with SessionLocal() as db:
        with lock_for(notes["listing_id"]):              # wait if a normal checkout is still saving
            if db.query(Booking).filter(Booking.payment_intent_id == pi["id"]).first():
                return                                   # already saved, nothing to fix
            if is_available(db, notes["listing_id"], notes["start"], notes["end"]):
                db.add(Booking(listing_id=notes["listing_id"], guest_id=notes["guest_id"], plate=notes["plate"],
                               start=notes["start"], end=notes["end"], amount=pi["amount"],
                               payment_intent_id=pi["id"], request_id=notes["request_id"]))
                db.commit()
            else:
                refund(pi["id"])                         # spot was taken meanwhile, so give the money back

@app.post("/stripe/webhook", include_in_schema=False)
async def stripe_webhook(request: Request):
    import stripe
    payload = await request.body()                       # the exact bytes Stripe sent (needed to check the signature)
    try:
        event = stripe.Webhook.construct_event(payload, request.headers.get("stripe-signature", ""), WEBHOOK_SECRET)
    except Exception:
        raise HTTPException(400, "Bad webhook signature.")   # not really from Stripe, so ignore it
    if event["type"] == "payment_intent.succeeded":
        await run_in_threadpool(recover_booking, event["data"]["object"])
    return {"received": True}




# ---------- create listing (hosts only) ----------
# hosts can only list for events within 5 miles of their saved address
HOST_RADIUS_M = 8047  
 

# ListingIn: what the create listing form sends. Times are "HH:MM" in the venue's own time zone.
class ListingIn(BaseModel):
    event_id: str
    price: float = Field(gt=0, le=500)
    start: str = Field(pattern=HHMM)          # when the spot opens
    end: str = Field(pattern=HHMM)            # latest pickup time
    overstay: float = Field(default=0, ge=0, le=100)
    security: str = Field(default="", max_length=200)
    stacked: bool = False

# Stops anyone who isn't a host with a saved address.
def require_host(u: User) -> None:
    if u.role != "host":
        raise HTTPException(403, "Only hosts can create listings.")
    if u.lat is None or not u.address:
        raise HTTPException(409, "Add your address before creating a listing.")

# GET /host/events: upcoming events at venues near the host's address, for the form's event list.
@app.get("/host/events", response_model=list[EventOut])
def host_events(u: Me, db: DB):
    require_host(u)
    cutoff = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    venue_ids = [v["tm_id"] for v in VENUES]
    rows = (db.query(Event)
            .filter(Event.date >= cutoff, Event.venue_id.in_(venue_ids), Event.status.notin_(HIDDEN_STATUSES))
            .order_by(Event.date, Event.time).all())
    near = [e for e in rows if haversine_m(u.lat, u.lng, e.lat, e.lng) <= HOST_RADIUS_M]
    return [EventOut(id=e.id, name=e.name, venue=e.venue, date=e.date, time=e.time,
                     lat=e.lat, lng=e.lng) for e in near]

# POST /listings: creates a listing at the host's saved address for one event.
# The host's coordinates were saved during the upgrade, so no geocoding is needed here.
@app.post("/listings", response_model=ListingOut, status_code=201)
def create_listing(d: ListingIn, u: Me, db: DB):
    require_host(u)

    e = db.get(Event, d.event_id)
    if not e or e.venue_id not in [v["tm_id"] for v in VENUES] or e.status in HIDDEN_STATUSES:
        raise HTTPException(404, "That event isn't available.")
    tz = ZoneInfo(e.timezone)
    if e.date < datetime.now(tz).strftime("%Y-%m-%d"):
        raise HTTPException(422, "This event has already happened.")

    dist = round(haversine_m(e.lat, e.lng, u.lat, u.lng))
    if dist > HOST_RADIUS_M:
        raise HTTPException(422, "Your address is too far from this venue.")

    if db.query(Listing).filter(Listing.host_id == u.id, Listing.event_id == e.id, Listing.active).first():
        raise HTTPException(409, "You already have a listing for this event.")

    # Turn the "HH:MM" times into full date-times in the venue's time zone.
    start_at = at(e.date, d.start, tz)
    end_at = at(e.date, d.end, tz)
    if end_at <= start_at:
        end_at += timedelta(days=1)   # the window runs past midnight
    if end_at - start_at > timedelta(hours=16):
        raise HTTPException(422, "The available window can be at most 16 hours.")

    l = Listing(host_id=u.id, event_id=e.id, address=u.address, price=round(d.price, 2),
                start_at=start_at, end_at=end_at, overstay=d.overstay, security=d.security.strip(),
                stacked=d.stacked, lat=u.lat, lng=u.lng, dist=dist, walk=max(1, round(dist / 80)))
    db.add(l)
    db.commit()
    return l


# ---------- my listings (hosts only) ----------
# HostListingOut: one listing plus its event's details, for the host's My listings page.
class HostListingOut(BaseModel):
    id: str; event: str; venue: str; date: str; timezone: str
    address: str; price: float; start_at: datetime; end_at: datetime; overstay: float
    security: str; stacked: bool; walk: int
    bookings: int   # how many confirmed bookings this spot has

# GET /host/listings: every active listing the logged-in host has created, soonest first.
@app.get("/host/listings", response_model=list[HostListingOut])
def host_listings(u: Me, db: DB):
    if u.role != "host":
        raise HTTPException(403, "Only hosts have listings.")
    rows = (db.query(Listing, Event).join(Event, Event.id == Listing.event_id)
            .filter(Listing.host_id == u.id, Listing.active)
            .order_by(Listing.start_at).all())
    counts = dict(db.query(Booking.listing_id, func.count(Booking.id))
                  .filter(Booking.status == "confirmed").group_by(Booking.listing_id).all())
    return [HostListingOut(id=l.id, event=e.name, venue=e.venue, date=e.date, timezone=e.timezone,
                           address=l.address, price=l.price, start_at=l.start_at, end_at=l.end_at,
                           overstay=l.overstay, security=l.security, stacked=l.stacked, walk=l.walk,
                           bookings=counts.get(l.id, 0)) for l, e in rows]

# POST /listings/{listing_id}/cancel: hides the host's listing and refunds anyone who booked it.
# Each refund is saved as it happens, so if one fails partway, the ones already refunded are recorded
# and the host can press cancel again to finish the rest.
@app.post("/listings/{listing_id}/cancel")
def cancel_listing(listing_id: str, u: Me, db: DB):
    l = db.get(Listing, listing_id)
    if not l or l.host_id != u.id:
        raise HTTPException(404, "Listing not found.")
    if not l.active:
        return {"refunded": 0}   # already canceled

    # Same lock as booking, so nobody can book this spot while it's being canceled.
    with lock_for(l.id):
        booked = db.query(Booking).filter(Booking.listing_id == l.id, Booking.status == "confirmed").all()
        for b in booked:
            try:
                refund(b.payment_intent_id)
            except Exception as ex:
                print("Refund failed while canceling listing:", repr(ex))
                raise HTTPException(502, "A guest's refund couldn't be processed, so the listing wasn't canceled. Try again in a few minutes.")
            b.status = "refunded"
            db.commit()
        l.active = False
        db.commit()
    return {"refunded": len(booked)}
# >>> DASHBOARD (new section)
# ---------- dashboard (guests) ----------
# The dashboard shows a guest all of their bookings in one place, split into "Upcoming" and "Past", with the spot details,
# the host's contact details and a receipt for each one. The dashboard page (dashboard.html) asks for this with ONE request.
from .services import receipt_url

# HostContactOut: the host details a guest is allowed to see for a booking THEY made.
# Every field has a fallback, so a host whose account is missing shows "Host details unavailable" instead of breaking the page.
class HostContactOut(BaseModel):
    name: str = "Host details unavailable"
    email: str = ""
    phone: str = ""

# ReceiptOut: the payment details for one booking, built from what we saved when the guest paid.
class ReceiptOut(BaseModel):
    number: str                       # the booking number, which doubles as the receipt number
    amount: float = 0                 # price paid, in dollars
    paid_at: datetime | None = None   # when the payment was taken
    payment_id: str = ""              # Stripe's id for the payment, useful if the guest ever has to ask about the charge

# DashBookingOut: everything the dashboard shows for one booking.
# The times are sent as full date-times, and the page shows them in the stadium's own time zone (the "timezone" field).
# Every field that could be missing in an old or damaged booking has a fallback, so the page never receives a hole.
class DashBookingOut(BaseModel):
    id: str; event: str; venue: str; date: str; timezone: str
    start_at: datetime | None = None; end_at: datetime | None = None
    address: str; walk: int = 0; security: str = ""; stacked: bool = False
    plate: str; status: str                  # status is "confirmed", "canceled" or "refunded" (the host canceled the spot)
    can_cancel: bool = False                 # True while the guest may still cancel (same rule as the Cancel button)
    host: HostContactOut
    receipt: ReceiptOut

# DashboardOut: the two lists the page shows. An empty list simply means "nothing to show here".
class DashboardOut(BaseModel):
    upcoming: list[DashBookingOut]
    past: list[DashBookingOut]

# Times read back from SQLite come without a time zone attached (PostgreSQL keeps it). This puts one back, so the browser
# shows the right hour. Booking hours were saved as Chicago times, and "paid at" as UTC. A missing time stays missing.
def with_zone(dt: datetime | None, tz) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=tz)

# Turns a time zone name like "America/Denver" into a time zone. A missing or unknown name falls back to Chicago.
def zone_or_chicago(name: str | None) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except Exception:
        return CHICAGO

# Builds the dashboard entry for ONE booking. The spot, event and host can each be None (for example a deleted account),
# and every one of those cases gets a safe fallback instead of an error.
def dash_booking(b: Booking, l: Listing | None, e: Event | None, host: User | None) -> DashBookingOut:
    tz = zone_or_chicago(e.timezone if e else None)
    return DashBookingOut(
        id=b.id,
        event=e.name if e else "Event no longer available",
        venue=e.venue if e else "",
        date=e.date if e else "",
        timezone=tz.key,
        start_at=with_zone(b.start_at, CHICAGO),
        end_at=with_zone(b.end_at, CHICAGO),
        address=l.address if l else "Spot no longer available",
        walk=(l.walk or 0) if l else 0,
        security=(l.security or "") if l else "",
        stacked=bool(l.stacked) if l else False,
        plate=b.plate or "",
        status=b.status or "confirmed",
        can_cancel=(b.status == "confirmed") and e is not None and cancel_allowed(e),
        host=HostContactOut(name=host.name, email=host.email, phone=host.phone) if host else HostContactOut(),
        receipt=ReceiptOut(number=b.id, amount=(b.amount or 0) / 100,
                           paid_at=with_zone(b.created_at, timezone.utc), payment_id=b.payment_intent_id or ""))

# Splits the bookings into "upcoming" and "past".
#   Upcoming = still confirmed AND not finished yet (the soonest one first).
#   Past     = everything else: finished bookings, and canceled or refunded ones (the most recent one first).
def split_bookings(items: list[DashBookingOut], now: datetime):
    upcoming = [i for i in items if i.status == "confirmed" and i.end_at and i.end_at > now]
    upcoming_ids = {i.id for i in upcoming}
    past = [i for i in items if i.id not in upcoming_ids]
    upcoming.sort(key=lambda i: i.start_at or i.end_at)      # a booking with no start time (damaged data) is sorted by its end time
    past.sort(key=lambda i: (i.start_at is not None, i.start_at or now), reverse=True)   # bookings with no start time go last
    return upcoming, past

# GET /dashboard/bookings: the signed-in guest's bookings, split into upcoming and past.
# SECURITY: whose bookings to show comes ONLY from the login token (u). There is deliberately no user id in the address or
# in the request, so changing a number in the address (like ?user_id=124) can't show anyone else's bookings, host contact
# details or receipts. Never add a "which user" input to this route.
@app.get("/dashboard/bookings", response_model=DashboardOut)
def dashboard_bookings(u: Me, db: DB):
    # outerjoin keeps a booking even if its spot or event row is missing, so one damaged booking can't hide the others.
    rows = (db.query(Booking, Listing, Event)
            .outerjoin(Listing, Listing.id == Booking.listing_id)
            .outerjoin(Event, Event.id == Listing.event_id)
            .filter(Booking.guest_id == u.id)
            .all())
    # Look up all the hosts in ONE query (instead of one query per booking).
    host_ids = {l.host_id for _, l, _ in rows if l}
    hosts = {h.id: h for h in db.query(User).filter(User.id.in_(host_ids)).all()} if host_ids else {}
    items = []
    for b, l, e in rows:
        try:
            items.append(dash_booking(b, l, e, hosts.get(l.host_id) if l else None))
        except Exception as ex:             # one damaged booking is skipped (and printed) instead of breaking the whole page
            print("Dashboard skipped booking", b.id, repr(ex))
    upcoming, past = split_bookings(items, datetime.now(timezone.utc))
    return DashboardOut(upcoming=upcoming, past=past)

# GET /bookings/{booking_id}/receipt: the link to Stripe's official receipt page for one booking.
# It is asked for only when the guest clicks "View Stripe receipt", not for every booking in the list, so the dashboard stays fast.
# Only the guest who made the booking can ask for it.
@app.get("/bookings/{booking_id}/receipt")
def booking_receipt(booking_id: str, u: Me, db: DB):
    b = db.get(Booking, booking_id)
    if not b or b.guest_id != u.id:
        raise HTTPException(404, "Booking not found.")
    try:
        url = receipt_url(b.payment_intent_id)
    except PaymentUnavailable:
        raise HTTPException(503, "We couldn't reach the payment system just now. Please try again in a few minutes.")
    if not url:
        raise HTTPException(404, "Stripe doesn't have a receipt page for this payment.")
    return {"url": url}
# <<< END DASHBOARD (new section)

# ---------- spot photos ----------
from .models import SpotPhoto
from .services import prepare_photo
MAX_PHOTOS = 5
MAX_UPLOAD_BYTES = 5 * 1024 * 1024   # 5 MB, before resizing
ALLOWED_TYPES = {"image/jpeg", "image/png", "image/webp"}

class PhotoOut(BaseModel):
    id: str
    url: str

# POST /host/photos: a host uploads one photo of their spot. It's resized, stripped of metadata, and saved.
@app.post("/host/photos", response_model=PhotoOut, status_code=201)
def upload_photo(u: Me, db: DB, photo: UploadFile = File(...)):
    require_host(u)
    count = db.query(SpotPhoto).filter(SpotPhoto.host_id == u.id).count()
    if count >= MAX_PHOTOS:
        raise HTTPException(409, f"You can have up to {MAX_PHOTOS} photos. Remove one to add another.")
    if photo.content_type not in ALLOWED_TYPES:
        raise HTTPException(415, "Upload a JPEG, PNG, or WebP image.")

    raw = photo.file.read(MAX_UPLOAD_BYTES + 1)   # reads at most one byte past the limit
    if len(raw) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "Photos must be under 5 MB.")
    data = prepare_photo(raw)
    if not data:
        raise HTTPException(422, "That file isn't a readable image.")

    p = SpotPhoto(host_id=u.id, data=data, position=count)
    db.add(p)
    db.commit()
    return PhotoOut(id=p.id, url=f"/photos/{p.id}")

# GET /photos/{id}: returns one photo as an image. Browsers may keep it for a day, since a photo never changes.
@app.get("/photos/{photo_id}")
def get_photo(photo_id: str, db: DB):
    p = db.get(SpotPhoto, photo_id)
    if not p:
        raise HTTPException(404, "Photo not found.")
    return Response(content=p.data, media_type="image/jpeg",
                    headers={"Cache-Control": "public, max-age=86400"})

# GET /host/photos: the logged-in host's photos, in display order.
# Only the ids are loaded, not the image data, so this stays fast.
@app.get("/host/photos", response_model=list[PhotoOut])
def list_photos(u: Me, db: DB):
    require_host(u)
    rows = (db.query(SpotPhoto.id).filter(SpotPhoto.host_id == u.id)
            .order_by(SpotPhoto.position).all())
    return [PhotoOut(id=r.id, url=f"/photos/{r.id}") for r in rows]

# DELETE /host/photos/{id}: removes one of the host's photos, then renumbers the rest so the order has no gaps.
@app.delete("/host/photos/{photo_id}", status_code=204)
def delete_photo(photo_id: str, u: Me, db: DB):
    p = db.get(SpotPhoto, photo_id)
    if not p or p.host_id != u.id:
        raise HTTPException(404, "Photo not found.")
    db.delete(p)
    db.flush()   # removes it before renumbering
    remaining = (db.query(SpotPhoto).filter(SpotPhoto.host_id == u.id)
                 .order_by(SpotPhoto.position).all())
    for i, photo in enumerate(remaining):
        photo.position = i
    db.commit()
    return Response(status_code=204)

# ---------- pages ----------
#Serves frontend HTML files for the root, login, and registration pages.
@app.get("/", include_in_schema=False)
def home():
    return FileResponse(STATIC / "index.html")
@app.get("/login", include_in_schema=False)
def login_page():
    return FileResponse(STATIC / "login.html")

@app.get("/register", include_in_schema=False)
def register_page():
    return FileResponse(STATIC / "register.html")

@app.get("/host_upgrade", include_in_schema=False)
def host_upgrade_page():
    return FileResponse(STATIC / "host.html")

@app.get("/create_listing", include_in_schema=False)
def create_listing_page():
    return FileResponse(STATIC / "create_listing.html")

@app.get("/my_bookings", include_in_schema=False)
def my_bookings_page():
    return FileResponse(STATIC / "my_bookings.html")

@app.get("/my_listings", include_in_schema=False)
def my_listings_page():
    return FileResponse(STATIC / "my_listings.html")

# >>> DASHBOARD (new): serves the dashboard page
@app.get("/dashboard", include_in_schema=False)
def dashboard_page():
    return FileResponse(STATIC / "dashboard.html")

@app.get("/help", include_in_schema=False)
def help_page():
    return FileResponse(STATIC / "help.html")
# <<< END DASHBOARD