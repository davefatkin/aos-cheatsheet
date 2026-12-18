<?xml version="1.0" encoding="UTF-8"?>
<gameSystem id="gs-1" name="Test System" xmlns="http://www.battlescribe.net/schema/gameSystemSchema">
  <sharedSelectionEntries>
    <selectionEntry id="tc-1" name="Test Card" type="upgrade">
      <profiles>
        <profile id="tcp-1" name="Test Card" typeName="Battle Tactic Card">
          <characteristics>
            <characteristic name="Card">Lorem card intro text.</characteristic>
            <characteristic name="Affray">Lorem One:
Lorem affray condition.</characteristic>
            <characteristic name="Strike">Lorem Two:
Lorem strike condition.</characteristic>
            <characteristic name="Domination">Lorem Three:
Lorem domination condition.</characteristic>
          </characteristics>
        </profile>
      </profiles>
    </selectionEntry>
    <selectionEntry id="shared-champ" name="Champion" type="upgrade">
      <profiles>
        <profile id="sc1" name="Champion" typeName="Ability (Passive)">
          <characteristics><characteristic name="Effect">Lorem champion one.</characteristic></characteristics>
        </profile>
        <profile id="sc2" name="Champion" typeName="Ability (Passive)">
          <characteristics><characteristic name="Effect">Lorem champion two.</characteristic></characteristics>
        </profile>
      </profiles>
    </selectionEntry>
    <selectionEntry id="shared-general" name="General" type="upgrade"/>
    <selectionEntry id="um-1" name="Universal Test Thing" type="unit">
      <categoryLinks>
        <categoryLink id="umc-1" name="MANIFESTATION" targetId="cat-man"/>
        <categoryLink id="umc-2" name="ENDLESS SPELL" targetId="cat-es"/>
      </categoryLinks>
      <profiles>
        <profile id="ump-1" name="Universal Test Thing" typeName="Manifestation">
          <characteristics>
            <characteristic name="Move">8"</characteristic>
            <characteristic name="Health">6</characteristic>
            <characteristic name="Save">6+</characteristic>
            <characteristic name="Banishment">7+</characteristic>
          </characteristics>
        </profile>
      </profiles>
    </selectionEntry>
  </sharedSelectionEntries>
</gameSystem>
