-- The strategy runner exists: drop the old "Live runner not built yet." note.
UPDATE strategies SET description = replace(description, ' Live runner not built yet.', '')
WHERE description LIKE '% Live runner not built yet.%';
