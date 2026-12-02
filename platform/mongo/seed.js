// Seeds the local Mongo with the Banchan menu (mongosh script).
//
// Ported from the ordering app's menu-service seed
// (Banchan Korean Website/services/menu-service/src/seed.js). Mongoose fills
// schema defaults on save; plain inserts do not, so the defaults are written
// out here explicitly. Skips seeding if the menu already exists, so restarting
// the stack never rewrites data (which would look like a burst of changes to
// CDC in phase 2).

// The replica set elects a primary a moment after rs.initiate().
for (let i = 0; i < 30 && !db.hello().isWritablePrimary; i++) sleep(1000);

if (db.menuitems.countDocuments() > 0) {
  print('mongo seed: menu already present, skipping');
  quit(0);
}

const now = new Date();
const slug = (s) => s.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/(^-|-$)/g, '');
const hours = (open, close) => ({ open, close });

const restaurantId = db.restaurants.insertOne({
  name: 'Banchan West Drayton',
  slug: 'banchan-west-drayton',
  address: { line1: '121 Faling Lane, West Drayton', city: 'London', postcode: 'UB7 8AG' },
  phone: '+44 20 7123 4567',
  openingHours: {
    monday: hours('11:00', '22:00'), tuesday: hours('11:00', '22:00'),
    wednesday: hours('11:00', '22:00'), thursday: hours('11:00', '22:00'),
    friday: hours('11:00', '23:00'), saturday: hours('11:00', '23:00'),
    sunday: hours('12:00', '21:00'),
  },
  deliveryRadius: 5, minimumOrder: 10, deliveryFee: 2.99, isActive: true,
  location: { type: 'Point', coordinates: [-0.4720, 51.5103] },
  createdAt: now, updatedAt: now,
}).insertedId;

const categoryNames = ['Meal Sets', 'Rice Bowls', 'Fried Chicken', 'Stews & Tteok', 'Sides', 'Drinks & Sweets'];
const categoryIds = {};
categoryNames.forEach((name, i) => {
  categoryIds[name] = db.categories.insertOne({
    name, slug: slug(name), description: '', image: null,
    sortOrder: i + 1, isActive: true, createdAt: now, updatedAt: now,
  }).insertedId;
});

// [category, name, description, price, allergens, dietary flags, isPopular]
const items = [
  ['Meal Sets', 'Bulgogi Beef Set', 'Sweet soy-marinated beef, steamed rice & two banchan', 8.50, ['soybeans', 'sesame'], { isHalal: true }, true],
  ['Meal Sets', 'Spicy Pork Set', 'Gochujang-glazed pork, steamed rice & two banchan', 8.50, ['soybeans', 'sesame'], {}, true],
  ['Meal Sets', 'Soy-Garlic Chicken Set', 'Crispy soy-garlic chicken, rice & two banchan', 8.50, ['gluten', 'soybeans'], { isHalal: true }, false],
  ['Meal Sets', 'Tofu Bibim Set', 'Veg bibimbap with grilled tofu, rice & banchan', 8.50, ['soybeans', 'sesame', 'eggs'], { isVegetarian: true }, false],
  ['Rice Bowls', 'Bibimbap', 'Rice, seasonal veg, beef, fried egg & gochujang', 9.50, ['eggs', 'sesame', 'soybeans'], {}, true],
  ['Rice Bowls', 'Bulgogi Bowl', 'Marinated beef, rice & house pickles', 9.50, ['soybeans', 'sesame'], { isHalal: true }, false],
  ['Rice Bowls', 'Spicy Pork Bowl', 'Gochujang pork over rice with house kimchi', 9.00, ['soybeans', 'sesame'], {}, false],
  ['Fried Chicken', 'Soy Garlic Chicken', 'Korean fried chicken, soy-garlic glaze · 6pc', 7.50, ['gluten', 'soybeans'], { isHalal: true }, true],
  ['Fried Chicken', 'Sweet & Spicy Chicken', 'Gochujang glaze, toasted sesame · 6pc', 7.50, ['gluten', 'soybeans', 'sesame'], { isHalal: true }, true],
  ['Stews & Tteok', 'Kimchi Jjigae', 'Aged kimchi & tofu stew with pork', 8.50, ['soybeans'], {}, false],
  ['Stews & Tteok', 'Sundubu Stew', 'Silky soft tofu stew with egg & veg', 8.50, ['eggs', 'soybeans', 'molluscs'], {}, false],
  ['Stews & Tteok', 'Tteokbokki', 'Chewy rice cakes in spicy gochujang sauce', 6.50, ['gluten', 'soybeans'], { isVegetarian: true }, true],
  ['Sides', 'Kimchi', 'House-fermented napa cabbage', 2.50, [], { isVegan: true, isGlutenFree: true }, false],
  ['Sides', 'Japchae', 'Stir-fried glass noodles with vegetables', 5.50, ['soybeans', 'sesame'], { isVegetarian: true }, false],
  ['Sides', 'Gimbap', 'Seaweed rice rolls with veg & egg · 8pc', 4.50, ['eggs', 'sesame'], {}, false],
  ['Sides', 'Mandu', 'Pan-fried pork & veg dumplings · 5pc', 4.50, ['gluten', 'soybeans'], {}, false],
  ['Sides', 'Haemul Pajeon', 'Crispy seafood & spring onion pancake', 6.00, ['gluten', 'eggs', 'crustaceans', 'molluscs'], {}, false],
  ['Drinks & Sweets', 'Sikhye', 'Sweet Korean rice punch', 2.50, [], { isVegan: true, isGlutenFree: true }, false],
  ['Drinks & Sweets', 'Patbingsu', 'Shaved ice with red bean & condensed milk', 5.50, ['milk'], { isVegetarian: true }, true],
  ['Drinks & Sweets', 'Hotteok', 'Sweet syrup-filled griddle pancake · 2pc', 3.50, ['gluten', 'nuts'], { isVegetarian: true }, false],
];

const sortOrder = {};
db.menuitems.insertMany(items.map(([category, name, description, price, allergens, dietary, isPopular]) => {
  sortOrder[category] = (sortOrder[category] || 0) + 1;
  return {
    name, description, price,
    category: categoryIds[category],
    image: null,
    availableAt: [restaurantId],
    dietary: { isVegetarian: false, isVegan: false, isGlutenFree: false, isHalal: false, ...dietary },
    allergens,
    calories: null, preparationTime: 15, isAvailable: true, isPopular,
    sortOrder: sortOrder[category],
    createdAt: now, updatedAt: now,
  };
}));

print(`mongo seed: 1 restaurant, ${categoryNames.length} categories, ${items.length} menu items`);
