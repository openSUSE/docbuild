"""Category lookup tests for deliverables."""

from lxml import etree  # type: ignore

from docbuild.models.deliverable import Deliverable


def test_desc_empty(root_categories_node: etree._ElementTree) -> None:
    """Test desc() generator when no descriptions exist."""
    first_node = root_categories_node.xpath(
        "(/product | /portal/product)/docset/resources/locale[@lang='en-us']/deliverable"
    )[0]
    deliverable = Deliverable(first_node)
    assert len(list(deliverable.xml.desc())) == 0


def test_categories_from_product(root_categories_node: etree._ElementTree) -> None:
    first_node = root_categories_node.xpath(
        "(/product | /portal/product)/docset/resources/locale[@lang='en-us']/deliverable"
    )[0]
    deliverable = Deliverable(first_node)
    assert len(list(deliverable.xml.categories())) == 1


def test_categories_from_root(root_categories_node: etree._ElementTree) -> None:
    first_node = root_categories_node.xpath(
        "(/product | /portal/product)/docset/resources/locale[@lang='en-us']/deliverable"
    )[0]
    deliverable = Deliverable(first_node)
    assert len(list(deliverable.xml.categories_from_root())) == 1


def test_all_categories(root_categories_node: etree._ElementTree) -> None:
    first_node = root_categories_node.xpath(
        "(/product | /portal/product)/docset/resources/locale[@lang='en-us']/deliverable"
    )[0]
    deliverable = Deliverable(first_node)
    assert len(list(deliverable.xml.all_categories)) == 2


def test_category_title_none_when_unset() -> None:
    """Return None when a deliverable has no category attribute."""
    xml_root = etree.fromstring(
        """
        <portal schemaversion="7.0">
          <product xml:id="sles">
            <name>SLES</name>
            <docset xml:id="sles-16.1" path="16.1">
              <version>16.1</version>
              <resources>
                <locale lang="en-us">
                  <branch>main</branch>
                  <deliverable xml:id="deliv-no-cat">
                    <dc file="DC-test"><format html="1"/></dc>
                  </deliverable>
                </locale>
              </resources>
            </docset>
          </product>
        </portal>
        """
    )
    node = xml_root.xpath("//deliverable[@xml:id='deliv-no-cat']")[0]
    deliverable = Deliverable(node)
    assert deliverable.xml.category_title is None


def test_category_title_uses_deliverable_lang_and_first_title() -> None:
    """Resolve category_title using deliverable language and return the first match."""
    xml_root = etree.fromstring(
        """
        <portal schemaversion="7.0">
          <categories>
            <category lang="en-us">
              <language xml:id="cat.ops"><title>Operations</title></language>
              <language xml:id="cat.sec"><title>Security</title></language>
            </category>
            <category lang="de-de">
              <language id="cat.ops"><title>Betrieb</title></language>
            </category>
          </categories>
          <product xml:id="sles">
            <name>SLES</name>
            <docset xml:id="sles-16.1" path="16.1">
              <version>16.1</version>
              <resources>
                <locale lang="de-de">
                  <branch>main</branch>
                  <deliverable xml:id="deliv-multi" category="cat.ops cat.sec">
                    <dc file="DC-test"><format html="1"/></dc>
                  </deliverable>
                </locale>
              </resources>
            </docset>
          </product>
        </portal>
        """
    )
    node = xml_root.xpath("//deliverable[@xml:id='deliv-multi']")[0]
    deliverable = Deliverable(node)
    assert deliverable.xml.category_title == "Betrieb"
