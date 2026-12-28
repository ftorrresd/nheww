-- The categorias are a list that the casa keeps, and nheww uses no other (#23).

-- Two names that differ only in accents, capitals or spaces are the same categoria, and `slug`, which is
-- unique, is how they are compared. One written in an older way is put right here, and the ones that
-- come out the same become the one with the most lançamentos.
CREATE TABLE same_category AS
SELECT c.id, first_value(c.id) OVER (
    PARTITION BY normalize(c.name)
    ORDER BY (SELECT count(*) FROM transactions t WHERE t.category_id = c.id) DESC, c.id
) AS kept FROM categories c;
UPDATE transactions SET category_id = (SELECT kept FROM same_category s WHERE s.id = category_id)
WHERE category_id IN (SELECT id FROM same_category WHERE id <> kept);
DELETE FROM categories WHERE id IN (SELECT id FROM same_category WHERE id <> kept);
DROP TABLE same_category;
UPDATE categories SET slug = '#' || id WHERE slug <> normalize(name);
UPDATE categories SET slug = normalize(name) WHERE slug = '#' || id;

-- What a categoria was called before it was renamed or merged. A memory note or an old message still
-- says that name, and it leads to where the lançamentos are now.
CREATE TABLE former_categories (
    slug        TEXT PRIMARY KEY,
    category_id INTEGER NOT NULL REFERENCES categories (id) ON DELETE CASCADE
);
CREATE INDEX former_categories_idx ON former_categories (category_id);

-- The name of a categoria that is not on the list and that a question offered to create.
ALTER TABLE questions ADD COLUMN new_category TEXT;

-- nheww was asked to merge two categorias, and put the button for it in the conversa: an item with a
-- text, like any other. The row is there for as long as the button is.
CREATE TABLE merge_offers (
    message_id INTEGER PRIMARY KEY REFERENCES messages (id),
    source_id  INTEGER NOT NULL REFERENCES categories (id) ON DELETE CASCADE,
    target_id  INTEGER NOT NULL REFERENCES categories (id) ON DELETE CASCADE
);

-- What a new casa starts with. One that has categorias or lançamentos already keeps what it has.
INSERT INTO categories (name, slug, description)
SELECT name, normalize(name), description FROM (
    SELECT 1 AS place, 'Mercado' AS name, 'Supermercado, feira, padaria, açougue, produtos de limpeza e de higiene' AS description
    UNION ALL SELECT 2, 'Restaurantes', 'Comer e beber fora: restaurante, lanchonete, bar, café, sorvete'
    UNION ALL SELECT 3, 'Delivery', 'Comida pronta pedida para entregar, pelo iFood ou direto com o restaurante'
    UNION ALL SELECT 4, 'Casa', 'Aluguel, condomínio, faxina, jardim, consertos, móveis, eletrodomésticos e utensílios'
    UNION ALL SELECT 5, 'Contas', 'Luz, água, gás, internet, telefone, impostos e tarifas do banco'
    UNION ALL SELECT 6, 'Transporte', 'Combustível, estacionamento, pedágio, ônibus, metrô, táxi, Uber, oficina e seguro do carro'
    UNION ALL SELECT 7, 'Saúde', 'Farmácia, consultas, exames, dentista, terapia e plano de saúde'
    UNION ALL SELECT 8, 'Educação', 'Escola, creche, cursos, livros e material escolar'
    UNION ALL SELECT 9, 'Diversão com a criança', 'Passeios, parques, brinquedos, festas e cinema com a criança'
    UNION ALL SELECT 10, 'Assinaturas', 'Streaming, música, aplicativos e outros serviços cobrados todo mês'
    UNION ALL SELECT 11, 'Outros', 'Só o que vocês decidirem pôr aqui'
)
WHERE NOT EXISTS (SELECT 1 FROM categories) AND NOT EXISTS (SELECT 1 FROM transactions)
ORDER BY place;
