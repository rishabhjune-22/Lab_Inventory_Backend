def annotate_stock(components):
    for component in components:
        component.requestable = component.available > 0
        component.stock_quantity = component.available
        component.stock_unit = component.unit
        component.stock_label = 'In stock' if component.available >= 10 else ('Few stocks' if component.available else 'Out of stock')
        component.stock_badge = 'available' if component.available >= 10 else ('incomplete' if component.available else 'unavailable')
