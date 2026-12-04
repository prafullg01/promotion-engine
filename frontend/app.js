// API Configuration
const API_URL = 'http://localhost:8090';

let currentQuoteId = null;
let currentOrderId = null;

// Initialize app
document.addEventListener('DOMContentLoaded', () => {
    checkAPIStatus();
    loadActiveRules();
    
    // Check API status every 30 seconds
    setInterval(checkAPIStatus, 30000);
});

// Check if API is running
async function checkAPIStatus() {
    const statusEl = document.getElementById('apiStatus');
    try {
        const response = await fetch(`${API_URL}/health`);
        if (response.ok) {
            statusEl.className = 'status online';
            statusEl.innerHTML = '<span class="status-dot"></span><span>API Online</span>';
        } else {
            throw new Error('API not healthy');
        }
    } catch (error) {
        statusEl.className = 'status offline';
        statusEl.innerHTML = '<span class="status-dot"></span><span>API Offline</span>';
    }
}

// Add new cart item
function addCartItem() {
    const cartItems = document.getElementById('cartItems');
    const newItem = document.createElement('div');
    newItem.className = 'cart-item';
    newItem.innerHTML = `
        <input type="text" class="item-sku" placeholder="SKU">
        <input type="text" class="item-category" placeholder="Category">
        <input type="number" class="item-quantity" placeholder="Qty" value="1" min="1">
        <input type="number" class="item-price" placeholder="Price ($)" value="10.00" step="0.01" min="0">
        <button class="btn-remove" onclick="removeItem(this)">×</button>
    `;
    cartItems.appendChild(newItem);
}

// Remove cart item
function removeItem(button) {
    button.parentElement.remove();
}

// Get cart lines from UI
function getCartLines() {
    const items = document.querySelectorAll('.cart-item');
    const lines = [];
    
    items.forEach((item, index) => {
        const sku = item.querySelector('.item-sku').value.trim();
        const category = item.querySelector('.item-category').value.trim();
        const quantity = parseInt(item.querySelector('.item-quantity').value);
        const price = parseFloat(item.querySelector('.item-price').value);
        
        if (sku && quantity > 0 && price >= 0) {
            lines.push({
                line_id: `L${index + 1}`,
                sku: sku,
                category: category || 'general',
                quantity: quantity,
                price_minor: Math.round(price * 100)
            });
        }
    });
    
    return lines;
}

// Get customer context from UI
function getCustomerContext() {
    return {
        customer_id: document.getElementById('customerId').value.trim() || null,
        channel: document.getElementById('channel').value,
        branch: null
    };
}

// Calculate price
async function calculatePrice() {
    const cartLines = getCartLines();
    
    if (cartLines.length === 0) {
        alert('Please add at least one item to the cart');
        return;
    }
    
    const customer = getCustomerContext();
    
    const payload = {
        cart_lines: cartLines,
        customer: customer
    };
    
    try {
        const response = await fetch(`${API_URL}/quotes`, {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json'
            },
            body: JSON.stringify(payload)
        });
        
        if (!response.ok) {
            const error = await response.text();
            throw new Error(error);
        }
        
        const result = await response.json();
        displayPricingResult(result);
        currentQuoteId = result.quote_id;
        
        // Enable order section
        updateOrderSection();
        
    } catch (error) {
        alert(`Error calculating price: ${error.message}`);
        console.error(error);
    }
}

// Display pricing result
function displayPricingResult(result) {
    const resultEl = document.getElementById('pricingResult');
    
    const gross = result.gross_minor / 100;
    const discount = result.discount_minor / 100;
    const total = result.total_minor / 100;
    const savings = gross > 0 ? ((discount / gross) * 100).toFixed(1) : 0;
    
    let html = `
        <div class="pricing-breakdown">
            <div class="price-row">
                <span>Subtotal:</span>
                <span>$${gross.toFixed(2)}</span>
            </div>
            <div class="price-row discount">
                <span>Discount:</span>
                <span>-$${discount.toFixed(2)} (${savings}%)</span>
            </div>
            <div class="price-row total">
                <span>Total:</span>
                <span>$${total.toFixed(2)}</span>
            </div>
        </div>
    `;
    
    if (result.applied_rules && result.applied_rules.length > 0) {
        html += `
            <div class="applied-rules">
                <h3>🎉 Applied Promotions</h3>
        `;
        
        const ruleGroups = {};
        result.applied_rules.forEach(rule => {
            if (!ruleGroups[rule.rule_id]) {
                ruleGroups[rule.rule_id] = {
                    id: rule.rule_id,
                    saving: 0,
                    units: 0
                };
            }
            ruleGroups[rule.rule_id].saving += rule.saving_minor;
            ruleGroups[rule.rule_id].units++;
        });
        
        Object.values(ruleGroups).forEach(group => {
            html += `
                <div class="applied-rule">
                    <strong>${group.id}</strong>: Saved $${(group.saving / 100).toFixed(2)} on ${group.units} unit(s)
                </div>
            `;
        });
        
        html += `</div>`;
    }
    
    resultEl.innerHTML = html;
}

// Update order section
function updateOrderSection() {
    const orderSection = document.getElementById('orderSection');
    
    if (currentQuoteId && !currentOrderId) {
        orderSection.innerHTML = `
            <button class="btn-primary" onclick="createOrder()">📦 Create Order</button>
            <button class="btn-secondary" onclick="replayQuote()">🔄 Replay Quote</button>
        `;
    } else if (currentOrderId) {
        orderSection.innerHTML = `
            <div class="order-info">
                <div class="order-id">Order #${currentOrderId} created!</div>
            </div>
            <button class="btn-primary" onclick="confirmOrder()">✅ Confirm Order</button>
            <button class="btn-secondary" onclick="cancelOrder()">❌ Cancel Order</button>
        `;
    }
}

// Create order
async function createOrder() {
    if (!currentQuoteId) {
        alert('Please calculate a price first');
        return;
    }
    
    try {
        const response = await fetch(`${API_URL}/orders`, {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json'
            },
            body: JSON.stringify({
                quote_id: currentQuoteId
            })
        });
        
        if (!response.ok) {
            throw new Error('Failed to create order');
        }
        
        const result = await response.json();
        currentOrderId = result.order_id;
        updateOrderSection();
        
    } catch (error) {
        alert(`Error creating order: ${error.message}`);
    }
}

// Confirm order
async function confirmOrder() {
    if (!currentOrderId) return;
    
    try {
        const response = await fetch(`${API_URL}/orders/${currentOrderId}/confirm`, {
            method: 'POST'
        });
        
        if (!response.ok) {
            throw new Error('Failed to confirm order');
        }
        
        alert('Order confirmed successfully! ✅');
        resetOrder();
        
    } catch (error) {
        alert(`Error confirming order: ${error.message}`);
    }
}

// Cancel order
async function cancelOrder() {
    if (!currentOrderId) return;
    
    if (!confirm('Are you sure you want to cancel this order?')) {
        return;
    }
    
    try {
        const response = await fetch(`${API_URL}/orders/${currentOrderId}/cancel`, {
            method: 'POST'
        });
        
        if (!response.ok) {
            throw new Error('Failed to cancel order');
        }
        
        alert('Order cancelled');
        resetOrder();
        
    } catch (error) {
        alert(`Error cancelling order: ${error.message}`);
    }
}

// Replay quote
async function replayQuote() {
    if (!currentQuoteId) return;
    
    try {
        const response = await fetch(`${API_URL}/quotes/${currentQuoteId}/replay`);
        
        if (!response.ok) {
            throw new Error('Failed to replay quote');
        }
        
        const result = await response.json();
        
        if (result.matches) {
            alert('✅ Replay matches! Price is consistent.');
        } else {
            alert(`⚠️ Replay does not match!\nOriginal: $${result.original_total_minor / 100}\nReplay: $${result.replay_total_minor / 100}`);
        }
        
    } catch (error) {
        alert(`Error replaying quote: ${error.message}`);
    }
}

// Reset order state
function resetOrder() {
    currentQuoteId = null;
    currentOrderId = null;
    document.getElementById('orderSection').innerHTML = '<p class="text-muted">Calculate a price first to create an order</p>';
}

// Load active rules
async function loadActiveRules() {
    const rulesEl = document.getElementById('activeRules');
    
    try {
        const response = await fetch(`${API_URL}/rule-sets/active`);
        
        if (!response.ok) {
            throw new Error('Failed to load rules');
        }
        
        const result = await response.json();
        displayRules(result.rules);
        
    } catch (error) {
        rulesEl.innerHTML = '<div class="loading">No active rules</div>';
    }
}

// Display rules
function displayRules(rules) {
    const rulesEl = document.getElementById('activeRules');
    
    if (rules.length === 0) {
        rulesEl.innerHTML = '<div class="loading">No active promotions</div>';
        return;
    }
    
    rulesEl.innerHTML = rules.map(rule => {
        let details = '';
        
        if (rule.type === 'percent_off') {
            details = `${rule.percent_bp / 100}% off`;
        } else if (rule.type === 'fixed_off') {
            details = `$${rule.fixed_minor / 100} off`;
        }
        
        if (rule.target) {
            if (rule.target.category) {
                details += ` on ${rule.target.category}`;
            } else if (rule.target.sku) {
                details += ` on ${rule.target.sku}`;
            }
        }
        
        return `
            <div class="rule-item">
                <div class="rule-header">
                    <span class="rule-id">${rule.id}</span>
                    <span class="rule-type">${rule.type}</span>
                </div>
                <div class="rule-details">${details}</div>
                <div class="rule-details" style="font-size: 0.85em; margin-top: 5px;">
                    Priority: ${rule.priority} | ${rule.stackable ? 'Stackable' : 'Non-stackable'}
                </div>
            </div>
        `;
    }).join('');
}

// Show create rule modal
function showCreateRuleModal() {
    document.getElementById('ruleModal').style.display = 'block';
}

// Close rule modal
function closeRuleModal() {
    document.getElementById('ruleModal').style.display = 'none';
}

// Update rule fields based on type
function updateRuleFields() {
    const type = document.getElementById('newRuleType').value;
    
    if (type === 'percent_off') {
        document.getElementById('percentField').style.display = 'block';
        document.getElementById('fixedField').style.display = 'none';
    } else {
        document.getElementById('percentField').style.display = 'none';
        document.getElementById('fixedField').style.display = 'block';
    }
}

// Create rule
async function createRule() {
    const ruleId = document.getElementById('newRuleId').value.trim();
    const type = document.getElementById('newRuleType').value;
    const priority = parseInt(document.getElementById('newRulePriority').value);
    const category = document.getElementById('newRuleCategory').value.trim();
    const stackable = document.getElementById('newRuleStackable').checked;
    const channels = document.getElementById('newRuleChannels').value.trim();
    
    if (!ruleId) {
        alert('Please enter a rule ID');
        return;
    }
    
    const rule = {
        id: ruleId,
        type: type,
        priority: priority,
        group: null,
        stackable: stackable,
        target: category ? { category: category } : null,
        conditions: channels ? { channels: channels.split(',').map(c => c.trim()) } : null
    };
    
    if (type === 'percent_off') {
        const percent = parseFloat(document.getElementById('newRulePercent').value);
        rule.percent_bp = Math.round(percent * 100);
    } else {
        const fixed = parseFloat(document.getElementById('newRuleFixed').value);
        rule.fixed_minor = Math.round(fixed * 100);
    }
    
    try {
        // Create ruleset
        const createResponse = await fetch(`${API_URL}/rule-sets`, {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json'
            },
            body: JSON.stringify({
                rules: [rule]
            })
        });
        
        if (!createResponse.ok) {
            throw new Error('Failed to create ruleset');
        }
        
        const created = await createResponse.json();
        const version = created.version;
        
        // Publish ruleset
        const publishResponse = await fetch(`${API_URL}/rule-sets/${version}/publish`, {
            method: 'POST'
        });
        
        if (!publishResponse.ok) {
            throw new Error('Failed to publish ruleset');
        }
        
        alert('✅ Promotion created and published!');
        closeRuleModal();
        loadActiveRules();
        
    } catch (error) {
        alert(`Error creating rule: ${error.message}`);
    }
}

// Close modal on outside click
window.onclick = function(event) {
    const modal = document.getElementById('ruleModal');
    if (event.target == modal) {
        closeRuleModal();
    }
}
