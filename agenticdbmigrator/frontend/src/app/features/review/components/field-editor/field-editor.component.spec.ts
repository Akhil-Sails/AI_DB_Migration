import { ComponentFixture, TestBed } from '@angular/core/testing';
import { describe, it, expect, beforeEach } from 'vitest';
import { FieldEditorComponent } from './field-editor.component';
import { MappingFieldType } from '../../review.model';

function render(properties: Record<string, MappingFieldType>): ComponentFixture<FieldEditorComponent> {
  const fixture = TestBed.createComponent(FieldEditorComponent);
  fixture.componentRef.setInput('properties', properties);
  fixture.detectChanges();
  return fixture;
}

describe('FieldEditorComponent', () => {
  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [FieldEditorComponent],
    }).compileComponents();
  });

  it('renders one row per top-level field', () => {
    const fixture = render({ order_id: { type: 'keyword' }, total_amount: { type: 'double' } });
    const rows = fixture.nativeElement.querySelectorAll('.field-row');
    expect(rows.length).toBe(2);
    const displayRows = fixture.componentInstance.displayRows();
    expect(displayRows[0].node.name).toBe('order_id');
    expect(displayRows[0].node.type).toBe('keyword');
    expect(displayRows[1].node.name).toBe('total_amount');
    expect(displayRows[1].node.type).toBe('double');
  });

  it('adds a new empty root field', () => {
    const fixture = render({ order_id: { type: 'keyword' } });
    const addBtn: HTMLButtonElement = fixture.nativeElement.querySelector('.btn-add-row');
    addBtn.click();
    fixture.detectChanges();

    const rows = fixture.componentInstance.displayRows();
    expect(rows.length).toBe(2);
    expect(rows[1].node.name).toBe('');
    expect(rows[1].node.type).toBe('keyword');
  });

  it('removes a top-level field', () => {
    const fixture = render({ order_id: { type: 'keyword' }, total_amount: { type: 'double' } });
    const removeBtns: NodeListOf<HTMLButtonElement> = fixture.nativeElement.querySelectorAll('.btn-remove-row');
    removeBtns[0].click();
    fixture.detectChanges();

    const rows = fixture.componentInstance.displayRows();
    expect(rows.length).toBe(1);
    expect(rows[0].node.name).toBe('total_amount');
  });

  it('edits a field type', () => {
    const fixture = render({ total_amount: { type: 'integer' } });
    const id = fixture.componentInstance.displayRows()[0].node.id;
    fixture.componentInstance.updateType(id, 'double');
    expect(fixture.componentInstance.displayRows()[0].node.type).toBe('double');
  });

  it('disables Apply Changes when a field name is blank', () => {
    const fixture = render({ order_id: { type: 'keyword' } });
    const id = fixture.componentInstance.displayRows()[0].node.id;
    fixture.componentInstance.updateName(id, '');
    fixture.detectChanges();
    expect(fixture.componentInstance.canApply()).toBe(false);
  });

  it('disables Apply Changes when field names are duplicated', () => {
    const fixture = render({ order_id: { type: 'keyword' } });
    fixture.componentInstance.addRoot();
    fixture.detectChanges();
    const newId = fixture.componentInstance.displayRows()[1].node.id;
    fixture.componentInstance.updateName(newId, 'order_id');
    fixture.detectChanges();
    expect(fixture.componentInstance.canApply()).toBe(false);
  });

  it('emits applyChanges with the updated flat properties map', () => {
    const fixture = render({ order_id: { type: 'keyword' } });
    let emitted: Record<string, MappingFieldType> | undefined;
    fixture.componentInstance.applyChanges.subscribe((p) => (emitted = p));

    fixture.componentInstance.addRoot();
    fixture.detectChanges();
    const newRowId = fixture.componentInstance.displayRows()[1].node.id;
    fixture.componentInstance.updateName(newRowId, 'customer_name');
    fixture.componentInstance.updateType(newRowId, 'text');
    fixture.detectChanges();

    const applyBtn: HTMLButtonElement = fixture.nativeElement.querySelector('.btn-primary');
    applyBtn.click();

    expect(emitted).toEqual({
      order_id: { type: 'keyword' },
      customer_name: { type: 'text' },
    });
  });

  it('emits cancel when Cancel is clicked', () => {
    const fixture = render({ order_id: { type: 'keyword' } });
    let cancelled = false;
    fixture.componentInstance.cancel.subscribe(() => (cancelled = true));

    const cancelBtn: HTMLButtonElement = fixture.nativeElement.querySelector('.btn-secondary');
    cancelBtn.click();

    expect(cancelled).toBe(true);
  });

  it('shows expand and add-child buttons for object and nested type fields', () => {
    const fixture = render({
      customer: { type: 'object', properties: { name: { type: 'keyword' } } },
    });
    fixture.detectChanges();

    expect(fixture.nativeElement.querySelector('.btn-expand')).toBeTruthy();
    expect(fixture.nativeElement.querySelector('.btn-add-child')).toBeTruthy();
  });

  it('reveals child fields when an object field is expanded', () => {
    const fixture = render({
      customer: {
        type: 'object',
        properties: { name: { type: 'keyword' }, email: { type: 'text' } },
      },
    });

    // Initially collapsed — only the parent is visible
    expect(fixture.componentInstance.displayRows().length).toBe(1);

    const parentId = fixture.componentInstance.displayRows()[0].node.id;
    fixture.componentInstance.toggleExpand(parentId);
    fixture.detectChanges();

    // Parent + 2 children
    const rows = fixture.componentInstance.displayRows();
    expect(rows.length).toBe(3);
    expect(rows[1].depth).toBe(1);
    expect(rows[1].node.name).toBe('name');
    expect(rows[2].node.name).toBe('email');
  });

  it('adds a child field inside an object field and shows it when expanded', () => {
    const fixture = render({ product_model: { type: 'object', properties: {} } });
    const parentId = fixture.componentInstance.displayRows()[0].node.id;

    fixture.componentInstance.addChildField(parentId);
    fixture.detectChanges();

    // addChildField auto-expands the parent
    const rows = fixture.componentInstance.displayRows();
    expect(rows.length).toBe(2);
    expect(rows[1].depth).toBe(1);
    expect(rows[1].node.name).toBe('');
    expect(rows[1].node.type).toBe('keyword');
  });

  it('removes a child field without affecting the parent or siblings', () => {
    const fixture = render({
      customer: {
        type: 'object',
        properties: { name: { type: 'keyword' }, email: { type: 'text' } },
      },
    });
    const parentId = fixture.componentInstance.displayRows()[0].node.id;
    fixture.componentInstance.toggleExpand(parentId);
    fixture.detectChanges();

    const emailId = fixture.componentInstance
      .displayRows()
      .find((r) => r.node.name === 'email')!.node.id;
    fixture.componentInstance.removeField(emailId);
    fixture.detectChanges();

    const rows = fixture.componentInstance.displayRows();
    expect(rows.length).toBe(2);
    expect(rows[0].node.name).toBe('customer');
    expect(rows[1].node.name).toBe('name');
  });

  it('emits nested properties on apply', () => {
    const fixture = render({
      customer: {
        type: 'object',
        properties: { name: { type: 'keyword' } },
      },
    });
    let emitted: Record<string, MappingFieldType> | undefined;
    fixture.componentInstance.applyChanges.subscribe((p) => (emitted = p));

    const applyBtn: HTMLButtonElement = fixture.nativeElement.querySelector('.btn-primary');
    applyBtn.click();

    expect(emitted).toEqual({
      customer: {
        type: 'object',
        properties: { name: { type: 'keyword' } },
      },
    });
  });

  it('collapses expanded children when toggleExpand is called again', () => {
    const fixture = render({
      items: {
        type: 'nested',
        properties: { item_id: { type: 'keyword' } },
      },
    });
    const parentId = fixture.componentInstance.displayRows()[0].node.id;

    fixture.componentInstance.toggleExpand(parentId);
    expect(fixture.componentInstance.displayRows().length).toBe(2);

    fixture.componentInstance.toggleExpand(parentId);
    expect(fixture.componentInstance.displayRows().length).toBe(1);
  });
});
