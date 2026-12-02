```mermaid
erDiagram
  users ||--o{ wishlists : "владеет (owner_id)"
  wishlists ||--o{ items : "содержит (wishlist_id)"
  users |o--o{ items : "бронирует (booked_by_id)"
  users {
    int id PK
    bigint vk_id UK
    varchar username
    varchar full_name
    timestamp created_at
  }
  wishlists {
    int id PK
    int owner_id FK
    varchar title
    timestamp created_at
  }
  items {
    int id PK
    int wishlist_id FK
    varchar title
    text description
    varchar url
    numeric price
    int priority
    boolean is_booked
    int booked_by_id FK
    timestamp created_at
  }
```