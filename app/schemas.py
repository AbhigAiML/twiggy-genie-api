from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class Restaurant(BaseModel):
    id: str
    name: str
    city: str
    cuisine: str
    description: str
    lat: float
    lng: float
    rating: float
    open_hours: str
    is_open: bool
    price_band: int = Field(ge=1, le=4)


class Dish(BaseModel):
    id: str
    restaurant_id: str
    name: str
    veg_type: Literal["veg", "nonveg", "egg"]
    jain_friendly: bool
    spice_level: int = Field(ge=0, le=5)
    allergens: list[str]
    price: int
    prep_minutes: int
    rating: float


class MenuResponse(BaseModel):
    restaurant: Restaurant
    total_dishes: int
    dishes: list[Dish]


class ETAResponse(BaseModel):
    restaurant_id: str
    distance_km: float
    prep_minutes: int
    travel_minutes: int
    eta_minutes: int


class AddToCartRequest(BaseModel):
    user_id: str = Field(default="default", min_length=1)
    restaurant_id: str
    dish_id: str
    quantity: int = Field(default=1, ge=1, le=50)


class CartItem(BaseModel):
    restaurant_id: str
    dish_id: str
    name: str
    unit_price: int
    quantity: int
    line_total: int
    prep_minutes: int
    allergens: list[str]


class CartResponse(BaseModel):
    user_id: str
    restaurant_id: str | None = None
    items: list[CartItem]
    subtotal: int
    total_items: int


class PlaceOrderRequest(BaseModel):
    user_id: str = Field(default="default", min_length=1)
    user_lat: float
    user_lng: float
    confirmed: bool = False


class OrderResponse(BaseModel):
    order_id: str
    user_id: str
    restaurant_id: str
    items: list[CartItem]
    subtotal: int
    eta: ETAResponse
    status: Literal["confirmed"]