# P3 Promotion Engine - Frontend

## Overview

A simple, elegant web interface for testing and demonstrating the P3 Promotion Engine. Built with vanilla HTML, CSS, and JavaScript - no frameworks needed!

## Features

- ✅ **Shopping Cart Builder**: Add/remove items dynamically
- ✅ **Customer Context**: Set customer ID and channel
- ✅ **Live Pricing**: Calculate prices with active promotions
- ✅ **Promotion Manager**: View active promotions and create new ones
- ✅ **Order Management**: Create, confirm, and cancel orders
- ✅ **Quote Replay**: Verify price consistency
- ✅ **Real-time Status**: Monitor API health
- ✅ **Responsive Design**: Works on desktop and mobile

## Access

Once Docker is running:

```
http://localhost:8090
```

## Screenshots

### Main Interface
- Shopping cart with dynamic item management
- Customer context configuration
- Active promotions display
- Real-time pricing calculation

### Features in Action
1. **Add Items**: Build your cart with SKU, category, quantity, and price
2. **Apply Promotions**: Automatically applies best discount combination
3. **View Savings**: See detailed breakdown of discounts
4. **Manage Orders**: Create and manage orders from quotes

## API Integration

The frontend communicates with the backend API at `http://localhost:8090`:

- `GET /health` - Check API status
- `GET /rule-sets/active` - Load active promotions
- `POST /quotes` - Calculate pricing
- `GET /quotes/{id}/replay` - Verify price consistency
- `POST /orders` - Create orders
- `POST /orders/{id}/confirm` - Confirm orders
- `POST /orders/{id}/cancel` - Cancel orders
- `POST /rule-sets` - Create new promotions
- `POST /rule-sets/{version}/publish` - Publish promotions

## Example Usage

### 1. Add Items to Cart
```
SKU: SHIRT001
Category: clothing
Quantity: 2
Price: $30.00
```

### 2. Create a Promotion
```
Rule ID: SUMMER25
Type: Percent Off
Discount: 25%
Target Category: clothing
Channels: app, web
```

### 3. Calculate Price
Click "Calculate Price" to see:
- Subtotal: $60.00
- Discount: -$15.00 (25%)
- Total: $45.00

### 4. Create Order
Click "Create Order" and then:
- Confirm Order ✅ (locks the price)
- Cancel Order ❌ (releases offers)

## Technology Stack

- **HTML5**: Semantic markup
- **CSS3**: Modern styling with gradients and animations
- **Vanilla JavaScript**: No frameworks, pure ES6+
- **Fetch API**: RESTful API communication
- **Responsive Design**: Mobile-friendly layout

## File Structure

```
frontend/
├── index.html   # Main HTML structure
├── style.css    # Styles and animations
├── app.js       # JavaScript logic
└── README.md    # This file
```

## Customization

### Change API URL
Edit `app.js`:
```javascript
const API_URL = 'http://your-api-url:port';
```

### Modify Styling
Edit `style.css` to change:
- Colors (purple gradient theme)
- Fonts
- Spacing
- Animations

### Add Features
Extend `app.js` with:
- More rule types
- Advanced filtering
- Order history
- Analytics dashboard

## Browser Support

- ✅ Chrome 90+
- ✅ Firefox 88+
- ✅ Safari 14+
- ✅ Edge 90+

## Tips

1. **API Must Be Running**: Ensure Docker containers are up
2. **CORS**: Frontend served from same origin as API (via nginx)
3. **Console**: Open browser console (F12) for debugging
4. **Refresh**: Reload page to reset state

## Future Enhancements

- [ ] Order history view
- [ ] Advanced rule builder
- [ ] Real-time promotion analytics
- [ ] Multi-currency support
- [ ] Export/import cart configurations
- [ ] Dark mode toggle
